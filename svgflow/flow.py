"""Routed flow diagrams, analytical node shapes, and obstacle-avoiding orthogonal router (:class:`Flow` and :class:`FlowStyle`)."""

from __future__ import annotations

from bisect import bisect_left, bisect_right
import contextlib
import heapq
import math
from typing import TYPE_CHECKING, Any, Iterator, Literal, Mapping, Sequence
from xml.sax.saxutils import escape as xml_escape
import numpy as np

from . import _flow_layouts, _flow_milp, _flow_vpsc, canvas as _canvas_mod
from ._palettes import (
    FLOW_THEMES,
    ArrowStyle,
    Color,
    Directed,
    FlowSolver,
    FlowThemeName,
    NodeShape,
    Number,
    Point,
    Port,
    TextAnchor,
    TextBaseline,
    _FLOW_THEME_ALIASES,
    _parse_rgb_stop,
)
from .canvas import (
    Canvas,
    _measure_line_metrics,
    _measure_text_width,
    _tooltip_attrs,
    _wrap_text_math_aware,
)
from .external_figures import ExecutablePaths, tex2svg
from .katex_bundle import has_math_tokens
from .text_metrics import FontInput, is_bold, is_italic, resolve_font, text_width

if TYPE_CHECKING:
    from .figure import Figure


class FlowStyle:
    """Default appearance and layout parameters of nodes and edges in a :class:`Flow`.

    Every ``Flow`` drawing method falls back to these values for arguments
    left as ``None``, so a whole diagram can be restyled in one place::

        flow = Flow(400, 600, style=FlowStyle(node_color="aliceblue", edge_color="gray", arrow_style="stealth"))

    * ``node_shape``/``node_color``/``node_border``/``node_thickness``: node defaults
      (``node_shape="auto"`` sizes rounded rectangles automatically around labels, or
      compact circles for unlabeled vertices).
    * ``text_size``/``text_color``/``text_style``: node label text.
    * ``max_node_width``: automatic balanced word-wrapping threshold for long single-line
      ``"auto"`` node labels (``"auto"`` = ``max(185, 13 * text_size)``; ``None`` disables).
    * ``edge_color``/``edge_thickness``: edge strokes.
    * ``edge_text_size``/``edge_text_color``: edge labels (``None`` size defaults to
      ``0.875 * text_size`` for visual hierarchy; ``None`` color follows ``text_color``).
    * ``edge_halo``: subtle background stroke halo on edge labels (``True`` infers from
      canvas/theme background, ``False``/``None`` disables, or pass an explicit color).
    * ``directed``: optional diagram-wide default arrow direction when omitted per call.
    * ``label_gap``: gap between an edge and its label, in units of the label font size.
    * ``arrow_style``/``arrow_size``: arrowheads (``None`` style = the canvas' :attr:`arrow_style`).
    * ``stub``/``corner_radius``: elbow-edge routing defaults.
    * ``self_loop_size``: default size of self-loops.
    * ``outer_pad``: outer margin preserved when ``Flow`` auto-sizes or expands bounds.
    """

    def __init__(
        self,
        *,
        node_shape: NodeShape = "auto",
        node_color: Color = "#f8fafc",
        node_border: Color = "#1e293b",
        node_thickness: Number = 2,
        text_size: Number = 16,
        text_color: Color = "#0f172a",
        text_style: str | None = None,
        edge_color: Color = "#334155",
        edge_thickness: Number = 2,
        edge_text_size: Number | None = None,
        edge_text_color: Color | None = None,
        label_gap: Number = 0.4,
        arrow_style: ArrowStyle | None = None,
        arrow_size: Number = 1,
        stub: Number = 20,
        corner_radius: Number = 6,
        self_loop_size: Number = 100,
        outer_pad: Number = 12,
        max_node_width: Number | Literal["auto"] | None = "auto",
        edge_halo: Color | bool | None = True,
        directed: Directed | None = None,
        font: FontInput | None = None,
    ) -> None:
        """Store defaults for future node/edge calls; existing SVG is unchanged."""
        self.node_shape = node_shape
        self.node_color = node_color
        self.node_border = node_border
        self.node_thickness = node_thickness
        self.text_size = text_size
        self.text_color = text_color
        self.text_style = text_style
        self.edge_color = edge_color
        self.edge_thickness = edge_thickness
        self.edge_text_size = edge_text_size
        self.edge_text_color = edge_text_color
        self.label_gap = label_gap
        self.arrow_style = arrow_style
        self.arrow_size = arrow_size
        self.stub = stub
        self.corner_radius = corner_radius
        self.self_loop_size = self_loop_size
        self.outer_pad = outer_pad
        self.max_node_width = max_node_width
        self.edge_halo = edge_halo
        self.directed = directed
        self.font: str | None = resolve_font(font)

    @classmethod
    def themes(cls) -> list[str]:
        """Return all built-in flow theme preset names."""
        return list(FLOW_THEMES)

    @classmethod
    def theme(cls, name: FlowThemeName = "default", **overrides: Any) -> "FlowStyle":
        """Build a flow style from a named color preset in :data:`FLOW_THEMES`.

        Available presets include light themes (``"default"``, ``"ocean"``,
        ``"sky"``, ``"forest"``, ``"emerald"``, ``"sage"``, ``"teal"``,
        ``"sunlight"``, ``"amber"``, ``"sunset"``, ``"slate"``, ``"lavender"``,
        ``"minimal"``, ``"rose"``, ``"nord"``, ``"earth"``, ``"solarized"``)
        and dark themes (``"midnight"``, ``"carbon"``, ``"dracula"``,
        ``"ember"``, ``"evergreen"``, ``"abyss"``, ``"crimson"``,
        ``"solarized_dark"``). Keyword ``overrides`` replace any preset fields
        (e.g. ``node_shape=("rectangle", 60, 120, 10)``).
        """
        key = name
        if isinstance(name, str) and key not in FLOW_THEMES:
            norm = name.strip().lower().replace("-", "_").replace(" ", "_")
            key = _FLOW_THEME_ALIASES.get(norm, norm)  # type: ignore[assignment]
        if key not in FLOW_THEMES:
            raise ValueError(f"unknown flow theme {name!r}; available themes: {', '.join(FLOW_THEMES)}")
        values = dict(FLOW_THEMES[key])
        values.update(overrides)
        return cls(**values)

    def copy(self, **overrides: Any) -> "FlowStyle":
        """Return a copy with some attributes replaced."""
        values = dict(self.__dict__)
        values.update(overrides)
        return FlowStyle(**values)

    def __repr__(self) -> str:
        """Return the style class name and current keyword field values."""
        args = ', '.join(f'{k}={v!r}' for k, v in self.__dict__.items())
        return f'FlowStyle({args})'


class Flow(Canvas):
    """A Canvas with named nodes, automatic sizing/bounds protection, and routed edges.

    Pass explicit ``Flow(height, width)`` or omit dimensions (``Flow()`` /
    ``height="auto", width="auto"``) to size the SVG automatically around its
    nodes, loops, and edge labels. Even when explicit dimensions are given,
    ``auto_bounds=True`` (default) shifts and expands the canvas automatically
    whenever self-loops, curved arcs, feedback elbows, or labels exceed any edge.
    """

    def __init__(
        self,
        height: Number | Literal["auto"] = "auto",
        width: Number | Literal["auto"] = "auto",
        *,
        style: FlowStyle | None = None,
        font: FontInput | None = None,
        background: Color | None = None,
        auto_bounds: bool = True,
        solver: FlowSolver = "fast",
        time_limit: Number | None = 5.0,
        mip_rel_gap: Number = 0.01,
        fallback: bool = True,
        executables: ExecutablePaths | None = None,
    ) -> None:
        """Create an empty flow-diagram canvas whose defaults come from ``style``.

        Pass ``solver="milp"`` (requires optional ``scipy>=1.9``, i.e.
        ``pip install "svgflow[optimize]"``) to enable global joint Mixed-Integer
        Linear Programming across discrete port choices, obstacle-detour
        corridors, and discrete 2D label anchors paired with 1D VPSC continuous
        refinement. ``time_limit`` sets the HiGHS solve cap in seconds (``None``
        for unlimited), ``mip_rel_gap`` sets the relative optimality gap, and
        ``fallback=True`` falls back to the fast VPSC router if HiGHS returns no
        incumbent within ``time_limit``.
        """
        norm_solver = solver.strip().lower() if isinstance(solver, str) else ""
        if norm_solver not in ("fast", "milp"):
            raise ValueError(f"solver must be 'fast' or 'milp', got {solver!r}")
        if time_limit is not None and float(time_limit) <= 0.0:
            raise ValueError(f"time_limit must be positive or None, got {time_limit!r}")
        if float(mip_rel_gap) < 0.0:
            raise ValueError(f"mip_rel_gap must be >= 0, got {mip_rel_gap!r}")
        if norm_solver == "milp":
            _flow_milp.require_scipy_milp()

        resolved_style = style if style is not None else FlowStyle()
        eff_font = resolve_font(font) if font is not None else resolved_style.font
        auto_h = self._isAutoDim(height)
        auto_w = self._isAutoDim(width)
        if isinstance(height, str) and not auto_h:
            raise ValueError(f"height must be a positive number or 'auto', got {height!r}")
        if isinstance(width, str) and not auto_w:
            raise ValueError(f"width must be a positive number or 'auto', got {width!r}")
        init_h = 240.0 if auto_h else height
        init_w = 640.0 if auto_w else width
        Canvas.__init__(self, init_h, init_w, background=background, font=eff_font, executables=executables)
        self.style = resolved_style
        self.solver: FlowSolver = norm_solver  # type: ignore[assignment]
        self.time_limit: float | None = None if time_limit is None else float(time_limit)
        self.mip_rel_gap: float = float(mip_rel_gap)
        self.fallback: bool = bool(fallback)
        self.solver_diagnostics: _flow_milp.MilpSolverDiagnostics | None = None
        self._milp_dirty: bool = False
        self.nodes: dict[str, dict[str, Any]] = {}
        self.groups: dict[str, dict[str, Any]] = {}
        self.auto_bounds: bool = bool(auto_bounds)
        self._auto_height: bool = auto_h
        self._auto_width: bool = auto_w
        self._base_height: Number = init_h
        self._base_width: Number = init_w
        self._left_shift_x: float = 0.0
        self._top_shift_y: float = 0.0
        self._parent_figure: Figure | None = None
        self._static_bounds: list[tuple[float, float, float, float]] = []
        self._static_edge_segs: list[tuple[Point, Point]] = []
        self._static_label_boxes: list[tuple[float, float, float, float]] = []
        self._pair_edge_curvatures: dict[tuple[str, str], list[tuple[str, str, float]]] = {}
        self._elbow_records: list[dict[str, Any]] = []
        self._groups: list[dict[str, Any]] = []
        self._group_bg_cursor: int = 0
        self._group_cursor: int = 0
        self._batch_depth: int = 0

    @contextlib.contextmanager
    def batch(self) -> Iterator["Flow"]:
        """Defer elbow routing and label placement until the ``with flow.batch():`` block exits.

        Inside a batch block, nodes and edges may be added in any order (including
        calling :meth:`addElbowEdge` before :meth:`addNode`), and routing + label
        placement execute in a single pass when the outermost batch exits.
        """
        self._batch_depth += 1
        try:
            yield self
        except BaseException:
            self._batch_depth = max(0, self._batch_depth - 1)
            raise
        self._batch_depth = max(0, self._batch_depth - 1)
        if self._batch_depth == 0 and self._elbow_records:
            self._rebuildAllElbows()

    def solve(self) -> None:
        """Finalize pending global routing and label optimization immediately.

        Called automatically before SVG serialization (:meth:`toSvg`,
        :meth:`save`, :meth:`export`). Call explicitly when inspecting
        :attr:`solver_diagnostics` or routed polylines immediately after
        sequential :meth:`addElbowEdge` calls on a ``solver="milp"`` diagram.
        """
        if self.solver == "milp":
            self._milp_dirty = False
            self._rebuildAllElbows()
        elif self._elbow_records:
            self._rebuildAllElbows()

    def _ensureMilpSolved(self) -> None:
        """Run one pending global MILP pass if edges or obstacles changed outside ``batch()``."""
        if self.solver == "milp" and self._milp_dirty and self._batch_depth == 0:
            self._milp_dirty = False
            self._rebuildAllElbows()

    def _routeElbowRecords(self) -> None:
        """Pass 1: (re)route every elbow record with VPSC port placement and corridor nudging."""
        _flow_vpsc.route_all_elbows(self)

    def _defaultEdgeTextSize(self) -> float:
        """Return the effective default edge-label font size from :attr:`style`."""
        s = self.style
        if s.edge_text_size is not None:
            return float(s.edge_text_size)
        return round(0.875 * float(s.text_size), 2)

    def _edgeDefaults(
        self,
        color: Color | None,
        thickness: Number | None,
        text_color: Color | None,
        text_size: Number | None,
        arrow_size: Number | None,
        arrow_style: ArrowStyle | None,
    ) -> tuple[Color, Number, Color, Number, Number, ArrowStyle | None]:
        """Resolve omitted edge stroke, label and arrow values from FlowStyle."""
        s = self.style
        return (
            s.edge_color if color is None else color,
            s.edge_thickness if thickness is None else thickness,
            (s.edge_text_color or s.text_color) if text_color is None else text_color,
            self._defaultEdgeTextSize() if text_size is None else text_size,
            s.arrow_size if arrow_size is None else arrow_size,
            s.arrow_style if arrow_style is None else arrow_style,
        )

    def _requireNode(self, *ids: str) -> None:
        """Raise KeyError if any supplied node ID has not been registered."""
        for node_id in ids:
            if node_id not in self.nodes:
                raise KeyError(f'node {node_id} does not exist')

    @staticmethod
    def _isAutoDim(val: Any) -> bool:
        """Return True when a dimension should be sized automatically."""
        return val is None or (isinstance(val, str) and val.strip().lower() == 'auto')

    def _resolveAutoWrapWidth(self, text_size: Number) -> float | None:
        """Return the max single-line text width before auto-sized labels wrap cleanly."""
        mw = getattr(self.style, "max_node_width", "auto")
        if mw is None or mw is False:
            return None
        if isinstance(mw, str):
            if mw.strip().lower() == "auto":
                return max(185.0, 13.0 * float(text_size))
            raise ValueError(f"max_node_width must be a positive number, 'auto', or None, got {mw!r}")
        return max(32.0, float(mw))

    def _wrapNodeLabel(
        self,
        label: Any | None,
        text_size: Number,
        text_style: str | None = None,
        *,
        fixed_inner_w: float | None = None,
        auto_max_w: float | None = None,
        force_multiline: bool = False,
        latex: bool = False,
    ) -> Any | None:
        """Wrap ``label`` to fit ``fixed_inner_w`` or balance long ``"auto"`` labels."""
        if label is None or latex:
            return label
        size = float(text_size)
        font = self.default_font
        bold, italic = is_bold(None), is_italic(text_style)

        if fixed_inner_w is not None:
            limit = max(18.0, float(fixed_inner_w))
            raw_lines = [str(t) for t in label] if isinstance(label, (list, tuple)) else str(label).split("\n")
            if all(_measure_text_width(ln, size, font, bold, italic) <= limit + 0.5 for ln in raw_lines):
                return label
            out_lines: list[str] = []
            for ln in raw_lines:
                if _measure_text_width(ln, size, font, bold, italic) <= limit + 0.5:
                    out_lines.append(ln)
                else:
                    out_lines.extend(_wrap_text_math_aware(ln, size, limit, font, bold, italic))
            return out_lines

        if auto_max_w is not None and auto_max_w > 0:
            limit = max(24.0, float(auto_max_w))
            if isinstance(label, (list, tuple)) or "\n" in str(label):
                if not force_multiline:
                    return label
                raw_lines = [str(t) for t in label] if isinstance(label, (list, tuple)) else str(label).split("\n")
                if all(_measure_text_width(ln, size, font, bold, italic) <= limit + 0.5 for ln in raw_lines):
                    return label
                out_multi: list[str] = []
                for ln in raw_lines:
                    if _measure_text_width(ln, size, font, bold, italic) <= limit + 0.5:
                        out_multi.append(ln)
                    else:
                        out_multi.extend(_wrap_text_math_aware(ln, size, limit, font, bold, italic))
                return out_multi

            s_lbl = str(label)
            raw_w = _measure_text_width(s_lbl, size, font, bold, italic)
            if raw_w <= limit + 0.5:
                return label
            init_lines = _wrap_text_math_aware(s_lbl, size, limit, font, bold, italic)
            k = len(init_lines)
            if k <= 1:
                return label
            lo = max(24.0, raw_w / k)
            hi = limit
            best = init_lines
            for _ in range(9):
                mid = 0.5 * (lo + hi)
                cand = _wrap_text_math_aware(s_lbl, size, mid, font, bold, italic)
                if len(cand) <= k:
                    best = cand
                    hi = mid
                else:
                    lo = mid
            return best
        return label

    def _nodeTextBox(self, label: Any | None, text_size: Number, text_style: str | None = None, latex: bool = False) -> tuple[float, float, float, float]:
        """Return ``(box_h, box_w, text_h, text_w)`` for ``label`` with font-relative padding."""
        size = float(text_size)
        if label is None:
            text_w, text_h = 0.0, 1.2 * size
        elif latex:
            _, w, h = _canvas_mod.tex2svg(str(label), self.curr_latex_eq_num, executables=self.executables)
            scale = size / 16.0
            text_w, text_h = float(w) * scale, float(h) * scale
        else:
            font = self.default_font
            bold, italic = is_bold(None), is_italic(text_style)
            lines = self._textLines(label, size, font, bold, italic, None)
            if any(("$" in ln or "\\(" in ln or "\\[" in ln) and has_math_tokens(ln) for ln in lines):
                metrics = [_measure_line_metrics(ln, size, font, bold, italic) for ln in lines]
                text_w = max((m[0] for m in metrics), default=0.0)
                text_h = sum(max(1.2 * size, m[1] + m[2] + 0.22 * size) for m in metrics)
            else:
                line_widths = [text_width(line, size, font, bold, italic) for line in lines]
                text_w = max(line_widths, default=0.0)
                text_h = len(lines) * 1.2 * size
        pad_x = 0.6 * size
        pad_y = 0.4 * size
        return text_h + 2 * pad_y, text_w + 2 * pad_x, text_h, text_w

    def _measureEdgeLabelSpan(
        self,
        label: Any | None,
        text_size: Number,
        text_style: str | None = None,
        latex: bool = False,
    ) -> tuple[float, float]:
        """Return ``(width, height)`` of an edge label without padding."""
        if label is None or str(label) == "":
            return (0.0, 0.0)
        size = float(text_size)
        if latex:
            try:
                _, w, h = _canvas_mod.tex2svg(str(label), self.curr_latex_eq_num, executables=self.executables)
                scale = size / 16.0
                return (float(w) * scale, float(h) * scale)
            except (FileNotFoundError, RuntimeError):
                return (max(size, 0.52 * len(str(label)) * size), 1.25 * size)
        font = self.default_font
        bold, italic = is_bold(None), is_italic(text_style)
        lines = self._textLines(label, size, font, bold, italic, None)
        if any(("$" in ln or "\\(" in ln or "\\[" in ln) and has_math_tokens(ln) for ln in lines):
            metrics = [_measure_line_metrics(ln, size, font, bold, italic) for ln in lines]
            w = max((m[0] for m in metrics), default=0.0)
            h = sum(max(1.2 * size, m[1] + m[2] + 0.18 * size) for m in metrics)
            return (w, h)
        w = max((text_width(line, size, font, bold, italic) for line in lines), default=0.0)
        h = len(lines) * 1.2 * size
        return (w, h)

    def _flowTextBounds(
        self,
        label: Any,
        x: Number,
        y: Number,
        size: Number,
        *,
        rotation: Number = 0,
        anchor: TextAnchor = "middle",
        baseline: str = "middle",
        text_style: str | None = None,
        latex: bool = False,
    ) -> tuple[float, float, float, float]:
        """Return ``(x_min, y_min, x_max, y_max)`` for a flow node or edge label."""
        w, h = self._measureEdgeLabelSpan(label, size, text_style, latex)
        if anchor == "start":
            lx0, lx1 = 0.0, w
        elif anchor == "end":
            lx0, lx1 = -w, 0.0
        else:
            lx0, lx1 = -w / 2.0, w / 2.0
        if baseline == "hanging":
            ly0, ly1 = 0.0, h
        elif baseline in ("text-top", "auto"):
            ly0, ly1 = -h, 0.0
        else:
            ly0, ly1 = -h / 2.0, h / 2.0
        theta = math.radians(float(rotation))
        ct, st = math.cos(theta), math.sin(theta)
        fx, fy = float(x), float(y)
        xs = [fx + lx * ct - ly * st for lx in (lx0, lx1) for ly in (ly0, ly1)]
        ys = [fy + lx * st + ly * ct for lx in (lx0, lx1) for ly in (ly0, ly1)]
        return (min(xs), min(ys), max(xs), max(ys))

    def _edgeHaloColor(self) -> Color | None:
        """Resolve the subtle stroke-halo color for edge labels, or ``None`` when disabled."""
        halo = getattr(self.style, "edge_halo", True)
        if halo is False or halo is None:
            return None
        if isinstance(halo, str):
            return None if halo.strip().lower() == "none" else halo
        if self.background and self.background != "none" and not str(self.background).startswith("url("):
            return self.background
        if self._parent_figure is not None:
            pbg = getattr(self._parent_figure, "background", None)
            if pbg and pbg != "none" and not str(pbg).startswith("url("):
                return pbg
            slide_st = getattr(self._parent_figure, "slide_style", None)
            if slide_st is not None and slide_st.background and slide_st.background != "none":
                return slide_st.background
        nc = str(self.style.node_color or "").strip().lower()
        if nc.startswith("#") and len(nc) in (4, 7):
            try:
                r, g, b = _parse_rgb_stop(nc)
                lum = (0.2126 * r + 0.7152 * g + 0.0722 * b) / 255.0
                if lum < 0.35:
                    return "#0f172a"
            except ValueError:
                pass
        return "#ffffff"

    def _applyEdgeLabelHalo(self, start_idx: int) -> None:
        """Inject a subtle ``paint-order: stroke`` background knockout onto edge ``<text>`` elements."""
        halo_col = self._edgeHaloColor()
        if not halo_col:
            return
        safe_col = xml_escape(str(halo_col), {'"': "&quot;"})
        halo_attrs = (
            f' stroke="{safe_col}" stroke-width="3.6" stroke-linejoin="round"'
            f' stroke-linecap="round" paint-order="stroke" style="paint-order:stroke fill"'
        )
        for i in range(max(0, start_idx), len(self.contents)):
            el = self.contents[i]
            if isinstance(el, str) and el.startswith("<text"):
                pos = el.find(" transform=")
                if pos > 0:
                    self.contents[i] = el[:pos] + halo_attrs + el[pos:]

    def _recordStaticBounds(self, x0: Number, y0: Number, x1: Number, y1: Number) -> None:
        """Record a non-elbow bounding box and synchronize canvas dimensions."""
        vals = (float(x0), float(y0), float(x1), float(y1))
        if all(np.isfinite(v) for v in vals):
            self._static_bounds.append((min(vals[0], vals[2]), min(vals[1], vals[3]), max(vals[0], vals[2]), max(vals[1], vals[3])))
            if self.solver == "milp" and self._elbow_records:
                self._milp_dirty = True
            self._syncFlowBounds()

    def _syncFlowBounds(self) -> None:
        """Update shifts and dimensions when elements exceed canvas edges or dimensions are ``'auto'``."""
        if not self.auto_bounds and not (self._auto_width or self._auto_height):
            return
        boxes = list(self._static_bounds) + [rec["bounds"] for rec in self._elbow_records if "bounds" in rec]
        if not boxes:
            return
        min_x = min(b[0] for b in boxes)
        min_y = min(b[1] for b in boxes)
        max_x = max(b[2] for b in boxes)
        max_y = max(b[3] for b in boxes)

        pad = float(getattr(self.style, "outer_pad", 12.0))
        guard = min(2.0, pad)
        old_w, old_h = float(self.width), float(self.height)
        old_dx, old_dy = self._left_shift_x, self._top_shift_y

        tight_slide = bool(getattr(self, "_tight_in_slide", False) and getattr(self, "_used_auto_layout", False))

        if self._auto_width or tight_slide:
            dx = round(pad - min_x, 2)
            new_w: Number = round(max(40.0, (max_x - min_x) + 2.0 * pad), 2)
        elif self.auto_bounds:
            base_w = float(self._base_width)
            dx = round(pad - min_x, 2) if min_x < guard - 0.25 else 0.0
            req_r = (max_x + dx + pad) if max_x > base_w - guard + 0.25 else (base_w + dx)
            cand_w = max(base_w + dx, req_r)
            new_w = self._base_width if (dx == 0.0 and abs(cand_w - base_w) <= 0.25) else round(cand_w, 2)
        else:
            dx = 0.0
            new_w = self._base_width

        if self._auto_height or tight_slide:
            dy = round(pad - min_y, 2)
            new_h: Number = round(max(40.0, (max_y - min_y) + 2.0 * pad), 2)
        elif self.auto_bounds:
            base_h = float(self._base_height)
            dy = round(pad - min_y, 2) if min_y < guard - 0.25 else 0.0
            req_b = (max_y + dy + pad) if max_y > base_h - guard + 0.25 else (base_h + dy)
            cand_h = max(base_h + dy, req_b)
            new_h = self._base_height if (dy == 0.0 and abs(cand_h - base_h) <= 0.25) else round(cand_h, 2)
        else:
            dy = 0.0
            new_h = self._base_height

        self._left_shift_x = dx
        self._top_shift_y = dy
        self.width = new_w
        self.height = new_h
        if (
            self._parent_figure is not None
            and (
                abs(float(new_w) - old_w) > 0.25
                or abs(float(new_h) - old_h) > 0.25
                or abs(dx - old_dx) > 0.25
                or abs(dy - old_dy) > 0.25
            )
        ):
            self._parent_figure._syncSubplotGrowth()

    def _renderParts(self) -> tuple[list[str], list[str], set[str]]:
        """Serialize flow defs, contents (translated when auto-bounds shifted origin), and used fonts."""
        self._ensureMilpSolved()
        self._syncFlowBounds()
        defs, contents, fonts = Canvas._renderParts(self)
        if not self.contents:
            return defs, contents, fonts
        dx, dy = float(self._left_shift_x), float(self._top_shift_y)
        if abs(dx) <= 1e-6 and abs(dy) <= 1e-6:
            return defs, contents, fonts
        has_bg = bool(self.background and self.background != "none")
        prefix = contents[:1] if has_bg else []
        body = contents[1:] if has_bg else contents
        return defs, prefix + [f'<g transform="translate({dx:.2f} {dy:.2f})">', *body, "</g>"], fonts

    @staticmethod
    def _quadBounds(p0: Point, c: Point, p1: Point) -> tuple[float, float, float, float]:
        """Return exact ``(x_min, y_min, x_max, y_max)`` for a quadratic Bezier segment."""
        xs = [float(p0[0]), float(p1[0])]
        ys = [float(p0[1]), float(p1[1])]
        for axis, acc in ((0, xs), (1, ys)):
            a, b, d = float(p0[axis]), float(c[axis]), float(p1[axis])
            denom = a - 2.0 * b + d
            if abs(denom) > 1e-9:
                t = (a - b) / denom
                if 0.0 < t < 1.0:
                    mt = 1.0 - t
                    acc.append(mt * mt * a + 2.0 * mt * t * b + t * t * d)
        return (min(xs), min(ys), max(xs), max(ys))

    def _resolveNodeShapeSpec(
        self,
        shape: NodeShape | None,
        label: Any | None,
        *,
        for_layout: bool = False,
    ) -> tuple[tuple[Any, ...], bool]:
        """Resolve ``shape`` (including ``None`` and ``'auto'``) into ``(shape_tuple, is_auto_alias)``."""
        s = self.style
        eff = s.node_shape if shape is None else shape
        if isinstance(eff, str):
            if eff.strip().lower() == 'auto':
                base = s.node_shape
                if (isinstance(base, str) and base.strip().lower() == 'auto') or (
                    for_layout and base == ('circle', 20)
                ):
                    if not for_layout and (label is None or (isinstance(label, str) and label == "")):
                        return ('circle', 20), False
                    return ('rectangle', 'auto', 'auto', 10), True
                base_type = base if isinstance(base, str) else base[0]
                if base_type == 'rectangle' and not isinstance(base, str) and len(base) >= 4:
                    return ('rectangle', 'auto', 'auto', base[3]), True
                return (base_type, 'auto'), True
            return (eff,), False
        return tuple(eff), False

    def _computeNodeGeometry(
        self,
        shape: NodeShape | None,
        label: Any | None,
        text_size: Number,
        text_style: str | None,
        latex: bool,
        *,
        max_auto_text_w: float | None = None,
        force_wrap: bool = False,
        for_layout: bool = False,
    ) -> dict[str, Any]:
        """Single source of truth for Flow node label wrapping, resolved shape tuple, and outer dimensions."""
        shape_tup, is_auto = self._resolveNodeShapeSpec(shape, label, for_layout=for_layout)
        node_type = shape_tup[0]
        eff_wrap_w = self._resolveAutoWrapWidth(text_size) if max_auto_text_w is None else max_auto_text_w
        default_rect_corner = 10 if for_layout else 0

        if node_type == 'circle':
            raw_r = shape_tup[1] if len(shape_tup) >= 2 else 'auto'
            if self._isAutoDim(raw_r):
                is_auto = True
                wrapped_lbl = self._wrapNodeLabel(
                    label, text_size, text_style, auto_max_w=eff_wrap_w, force_multiline=force_wrap, latex=latex
                )
                box_h, box_w, _, _ = self._nodeTextBox(wrapped_lbl, text_size, text_style, latex)
                r = float(np.hypot(box_w, box_h) / 2.0)
            else:
                r = float(raw_r)
                inner_w = max(18.0, 2.0 * r / math.sqrt(2.0) - 0.8 * float(text_size))
                wrapped_lbl = self._wrapNodeLabel(label, text_size, text_style, fixed_inner_w=inner_w, latex=latex)
            return {
                'type': 'circle',
                'resolved_shape': ('circle', r),
                'r': r,
                'w': 2.0 * r,
                'h': 2.0 * r,
                'label': wrapped_lbl,
                'is_auto': is_auto,
            }

        if node_type == 'rectangle':
            if len(shape_tup) == 1 or (len(shape_tup) == 2 and self._isAutoDim(shape_tup[1])):
                raw_h, raw_w, corner = 'auto', 'auto', default_rect_corner
            else:
                raw_h, raw_w = shape_tup[1], shape_tup[2]
                corner = shape_tup[3] if len(shape_tup) >= 4 else 0
            if self._isAutoDim(raw_w):
                wrapped_lbl = self._wrapNodeLabel(
                    label, text_size, text_style, auto_max_w=eff_wrap_w, force_multiline=force_wrap, latex=latex
                )
            else:
                inner_w = max(18.0, float(raw_w) - 1.2 * float(text_size))
                wrapped_lbl = self._wrapNodeLabel(label, text_size, text_style, fixed_inner_w=inner_w, latex=latex)
            if self._isAutoDim(raw_h) or self._isAutoDim(raw_w):
                is_auto = True
                box_h, box_w, _, _ = self._nodeTextBox(wrapped_lbl, text_size, text_style, latex)
                h = box_h if self._isAutoDim(raw_h) else raw_h
                w = box_w if self._isAutoDim(raw_w) else raw_w
            else:
                h, w = raw_h, raw_w
                if wrapped_lbl is not None and isinstance(wrapped_lbl, list) and len(wrapped_lbl) > 1:
                    _, _, text_h, _ = self._nodeTextBox(wrapped_lbl, text_size, text_style, latex)
                    h = max(float(h), text_h + 0.6 * float(text_size))
            return {
                'type': 'rectangle',
                'resolved_shape': ('rectangle', float(h), float(w), corner),
                'rx': corner,
                'w': w,
                'h': h,
                'label': wrapped_lbl,
                'is_auto': is_auto,
            }

        if node_type == 'stadium':
            if len(shape_tup) == 1 or (len(shape_tup) == 2 and self._isAutoDim(shape_tup[1])):
                raw_h, raw_w = 'auto', 'auto'
            else:
                raw_h, raw_w = shape_tup[1], shape_tup[2]
            if self._isAutoDim(raw_w):
                wrapped_lbl = self._wrapNodeLabel(
                    label, text_size, text_style, auto_max_w=eff_wrap_w, force_multiline=force_wrap, latex=latex
                )
            else:
                est_h = float(text_size) * 2.0 if self._isAutoDim(raw_h) else float(raw_h)
                r_est = 0.5 * min(est_h, float(raw_w))
                yh_est = min(0.92 * r_est, 0.5 * max(float(text_size), est_h - 0.8 * float(text_size)))
                cap_est = 2.0 * (r_est - math.sqrt(max(r_est * r_est - yh_est * yh_est, 0.0)))
                inner_w = max(18.0, float(raw_w) - cap_est - 1.2 * float(text_size))
                wrapped_lbl = self._wrapNodeLabel(label, text_size, text_style, fixed_inner_w=inner_w, latex=latex)
            if self._isAutoDim(raw_h) or self._isAutoDim(raw_w):
                is_auto = True
                box_h, box_w, text_h, _ = self._nodeTextBox(wrapped_lbl, text_size, text_style, latex)
                h = box_h if self._isAutoDim(raw_h) else raw_h
                r_cap = float(h) / 2.0
                cap_inset = 2.0 * (r_cap - float(np.sqrt(max(r_cap ** 2 - (text_h / 2.0) ** 2, 0.0))))
                w = max(box_w + cap_inset, float(h)) if self._isAutoDim(raw_w) else raw_w
            else:
                h, w = raw_h, raw_w
                if wrapped_lbl is not None and isinstance(wrapped_lbl, list) and len(wrapped_lbl) > 1:
                    _, _, text_h, _ = self._nodeTextBox(wrapped_lbl, text_size, text_style, latex)
                    h = max(float(h), text_h + 0.6 * float(text_size))
            corner = min(h, w) / 2
            return {
                'type': 'stadium',
                'resolved_shape': ('stadium', float(h), float(w)),
                'rx': corner,
                'w': w,
                'h': h,
                'label': wrapped_lbl,
                'is_auto': is_auto,
            }

        if node_type == 'diamond':
            if len(shape_tup) == 1 or (len(shape_tup) == 2 and self._isAutoDim(shape_tup[1])):
                raw_h, raw_w = 'auto', 'auto'
            else:
                raw_h, raw_w = shape_tup[1], shape_tup[2]
            if self._isAutoDim(raw_w):
                d_max_w = eff_wrap_w if (eff_wrap_w is None or force_wrap) else max(120.0, 0.72 * eff_wrap_w)
                wrapped_lbl = self._wrapNodeLabel(
                    label, text_size, text_style, auto_max_w=d_max_w, force_multiline=force_wrap, latex=latex
                )
            else:
                inner_w = max(18.0, float(raw_w) / 1.86 - 1.15 * float(text_size))
                wrapped_lbl = self._wrapNodeLabel(label, text_size, text_style, fixed_inner_w=inner_w, latex=latex)
            if self._isAutoDim(raw_h) or self._isAutoDim(raw_w):
                is_auto = True
                box_h, box_w, _, _ = self._nodeTextBox(wrapped_lbl, text_size, text_style, latex)
                h = 1.86 * box_h if self._isAutoDim(raw_h) else raw_h
                w = 1.86 * box_w if self._isAutoDim(raw_w) else raw_w
            else:
                h, w = raw_h, raw_w
                if wrapped_lbl is not None and isinstance(wrapped_lbl, list) and len(wrapped_lbl) > 1:
                    box_h, _, _, _ = self._nodeTextBox(wrapped_lbl, text_size, text_style, latex)
                    h = max(float(h), 1.86 * box_h)
            return {
                'type': 'diamond',
                'resolved_shape': ('diamond', float(h), float(w)),
                'w': w,
                'h': h,
                'label': wrapped_lbl,
                'is_auto': is_auto,
            }

        if node_type == 'ellipse':
            if len(shape_tup) == 1 or (len(shape_tup) == 2 and self._isAutoDim(shape_tup[1])):
                raw_a, raw_b = 'auto', 'auto'
            else:
                raw_a, raw_b = shape_tup[1], shape_tup[2]
            if self._isAutoDim(raw_a):
                wrapped_lbl = self._wrapNodeLabel(
                    label, text_size, text_style, auto_max_w=eff_wrap_w, force_multiline=force_wrap, latex=latex
                )
            else:
                inner_w = max(18.0, 2.0 * float(raw_a) / math.sqrt(2.0) - 0.8 * float(text_size))
                wrapped_lbl = self._wrapNodeLabel(label, text_size, text_style, fixed_inner_w=inner_w, latex=latex)
            if self._isAutoDim(raw_a) or self._isAutoDim(raw_b):
                is_auto = True
                box_h, box_w, _, _ = self._nodeTextBox(wrapped_lbl, text_size, text_style, latex)
                a = float(box_w / np.sqrt(2.0)) if self._isAutoDim(raw_a) else raw_a
                b = float(box_h / np.sqrt(2.0)) if self._isAutoDim(raw_b) else raw_b
            else:
                a, b = raw_a, raw_b
            return {
                'type': 'ellipse',
                'resolved_shape': ('ellipse', float(a), float(b)),
                'a': a,
                'b': b,
                'w': 2 * a,
                'h': 2 * b,
                'label': wrapped_lbl,
                'is_auto': is_auto,
            }

        if node_type in ('parallelogram', 'paralellogram'):
            if len(shape_tup) == 1 or (len(shape_tup) == 2 and self._isAutoDim(shape_tup[1])):
                raw_d1, raw_d2, ang_deg = 'auto', 'auto', 60
            else:
                raw_d1, raw_d2 = shape_tup[1], shape_tup[2]
                ang_deg = shape_tup[3] if len(shape_tup) >= 4 else 60
            angle = ang_deg * np.pi / 180
            if self._isAutoDim(raw_d1) and self._isAutoDim(raw_d2):
                is_auto = True
                wrapped_lbl = self._wrapNodeLabel(
                    label, text_size, text_style, auto_max_w=eff_wrap_w, force_multiline=force_wrap, latex=latex
                )
                box_h, box_w, _, _ = self._nodeTextBox(wrapped_lbl, text_size, text_style, latex)
                h_p = float(box_h)
                v_p = float(box_w) / 2.0
                u_p = v_p + 0.28 * h_p
                d1 = float(math.hypot(2.0 * u_p, h_p))
                d2 = float(math.hypot(2.0 * v_p, h_p))
                cos_a = max(-0.99999999, min(0.99999999, (4.0 * u_p * v_p - h_p * h_p) / max(d1 * d2, 1e-9)))
                angle = math.acos(cos_a)
                ang_out = math.degrees(angle)
            elif self._isAutoDim(raw_d1) or self._isAutoDim(raw_d2):
                is_auto = True
                wrapped_lbl = self._wrapNodeLabel(
                    label, text_size, text_style, auto_max_w=eff_wrap_w, force_multiline=force_wrap, latex=latex
                )
                box_h, box_w, _, _ = self._nodeTextBox(wrapped_lbl, text_size, text_style, latex)
                u_d1, u_d2 = 4.0 / 3.0, 1.0
                u_a = np.sqrt((u_d1 / 2) ** 2 + (u_d2 / 2) ** 2 - u_d1 * u_d2 * np.cos(angle) / 2)
                u_b = np.sqrt((u_d1 / 2) ** 2 + (u_d2 / 2) ** 2 + u_d1 * u_d2 * np.cos(angle) / 2)
                u_w = np.abs(u_d1 ** 2 - u_d2 ** 2) / (4 * u_b)
                u_h = np.sqrt(u_a ** 2 + u_w ** 2)
                u_u = np.sqrt(max(u_d1 ** 2 - u_h ** 2, 0.0)) / 2
                u_v = np.sqrt(max(u_d2 ** 2 - u_h ** 2, 0.0)) / 2
                inscribed_w = max(2 * min(u_u, u_v), 1e-6)
                scale = max(box_h / max(u_h, 1e-6), box_w / inscribed_w)
                d1 = float(u_d1 * scale) if self._isAutoDim(raw_d1) else raw_d1
                d2 = float(u_d2 * scale) if self._isAutoDim(raw_d2) else raw_d2
                ang_out = float(ang_deg)
            else:
                d1, d2 = raw_d1, raw_d2
                ang_out = float(ang_deg)
                wrapped_lbl = label
            a = np.sqrt((d1 / 2) ** 2 + (d2 / 2) ** 2 - d1 * d2 * np.cos(angle) / 2)
            b = np.sqrt((d1 / 2) ** 2 + (d2 / 2) ** 2 + d1 * d2 * np.cos(angle) / 2)
            w_aux = np.abs(d1 ** 2 - d2 ** 2) / (4 * b)
            h = np.sqrt(a ** 2 + w_aux ** 2)
            u = np.sqrt(d1 ** 2 - h ** 2) / 2
            v = np.sqrt(d2 ** 2 - h ** 2) / 2
            if not (self._isAutoDim(raw_d1) or self._isAutoDim(raw_d2)):
                inscribed_w = max(18.0, 2.0 * float(min(u, v)) - 0.8 * float(text_size))
                wrapped_lbl = self._wrapNodeLabel(label, text_size, text_style, fixed_inner_w=inscribed_w, latex=latex)
            return {
                'type': 'parallelogram',
                'resolved_shape': ('parallelogram', float(d1), float(d2), ang_out),
                'u': u,
                'v': v,
                'w': 2 * max(u, v),
                'h': h,
                'label': wrapped_lbl,
                'is_auto': is_auto,
            }

        raise ValueError(
            f"invalid node shape {node_type}: supported node shapes are: circle, rectangle, stadium, diamond, ellipse, parallelogram"
        )

    def _wrapFlowTooltip(
        self,
        start_idx: int,
        tooltip: str | tuple[str | None, str] | None,
        *,
        default_header: Any | None = None,
        latex_header: bool = False,
        accent_color: Color | None = None,
        hit_element: str | None = None,
    ) -> None:
        """Wrap elements appended since ``start_idx`` in an interactive tooltip ``<g>`` when ``tooltip`` is set."""
        if tooltip is None or tooltip is False:
            return
        if isinstance(tooltip, tuple) and len(tooltip) == 2:
            hdr = None if tooltip[0] is None else str(tooltip[0])
            body = "" if tooltip[1] is None else str(tooltip[1])
        else:
            body = str(tooltip)
            if default_header is not None and not latex_header:
                if isinstance(default_header, (list, tuple)):
                    hdr = " ".join(str(t).strip() for t in default_header if str(t).strip())
                else:
                    hdr = " ".join(line.strip() for line in str(default_header).splitlines() if line.strip())
                hdr = hdr or None
            else:
                hdr = None
        if not body:
            return
        attrs = _tooltip_attrs(body, header=hdr, color=accent_color, cls="sf-mark")
        inner = ([hit_element] if hit_element else []) + self.contents[start_idx:]
        self.contents[start_idx:] = [f"<g{attrs}>\n" + "\n".join(inner) + "\n</g>"]

    def addNode(self, id: str, x: Number, y: Number, shape: NodeShape | None = None, label: Any | None = None, color: Color | None = None, border: Color | None = None, thickness: Number | None = None, opacity: Number = 1, text_color: Color | None = None, text_size: Number | None = None, text_style: str | None = None, latex: bool = False, *, tooltip: str | tuple[str | None, str] | None = None) -> None:
        """Add a uniquely named node centered at canvas point ``(x, y)``.

        Supported shape tuples are ``('circle', radius)``,
        ``('rectangle', height, width[, corner_radius])``,
        ``('stadium', height, width)`` (pill shape),
        ``('diamond', height, width)`` (rhombus decision node),
        ``('ellipse', horizontal_radius, vertical_radius)``, and
        ``('parallelogram', diagonal1, diagonal2, angle_degrees)``.
        The legacy spelling ``'paralellogram'`` is also accepted. Diagonals
        and angle must describe a nondegenerate shape. Duplicate IDs raise
        ``KeyError``; unknown shapes raise ``ValueError``.

        Pass ``'auto'`` for any dimension (the default in :class:`FlowStyle`)
        to size the node automatically from ``label``'s measured font metrics
        with balanced wrapping for long single-line labels. When a fixed width
        is supplied, over-wide labels automatically wrap to fit inside the node.
        """
        if id in self.nodes:
            raise KeyError(f'another node with id: {id} already exists')
        s = self.style
        color = s.node_color if color is None else color
        border = s.node_border if border is None else border
        thickness = s.node_thickness if thickness is None else thickness
        text_color = s.text_color if text_color is None else text_color
        text_size = s.text_size if text_size is None else text_size
        text_style = s.text_style if text_style is None else text_style
        geom = self._computeNodeGeometry(shape, label, text_size, text_style, latex, for_layout=False)
        node_type = geom['type']
        label = geom['label']
        start_idx = len(self.contents)
        fx, fy = float(x), float(y)
        th_half = float(thickness) / 2.0

        if node_type == 'circle':
            r = geom['r']
            self.nodes[id] = {'x': x, 'y': y, 'r': r, 'h': 2 * r, 'w': 2 * r, 'label': label, 'type': 'circle'}
            self.addCircle(x, y, r, color, border, thickness, opacity)
            nb = (fx - r - th_half, fy - r - th_half, fx + r + th_half, fy + r + th_half)
        elif node_type in ('rectangle', 'stadium'):
            h, w, corner = geom['h'], geom['w'], geom['rx']
            self.nodes[id] = {'x': x, 'y': y, 'h': h, 'w': w, 'rx': corner, 'label': label, 'type': node_type}
            self.addRectangle(h, w, x - w / 2, y - h / 2, color=color, border=border, thickness=thickness, opacity=opacity, corner_radius=corner)
            nb = (fx - float(w) / 2 - th_half, fy - float(h) / 2 - th_half, fx + float(w) / 2 + th_half, fy + float(h) / 2 + th_half)
        elif node_type == 'diamond':
            h, w = geom['h'], geom['w']
            points = [(x, y - h / 2), (x + w / 2, y), (x, y + h / 2), (x - w / 2, y)]
            self.nodes[id] = {'points': points, 'x': x, 'y': y, 'h': h, 'w': w, 'label': label, 'type': 'diamond'}
            self.addPolygon(points, color=color, border=border, thickness=thickness, opacity=opacity)
            nb = (fx - float(w) / 2 - th_half, fy - float(h) / 2 - th_half, fx + float(w) / 2 + th_half, fy + float(h) / 2 + th_half)
        elif node_type == 'ellipse':
            a, b = geom['a'], geom['b']
            self.nodes[id] = {'x': x, 'y': y, 'a': a, 'b': b, 'h': 2 * b, 'w': 2 * a, 'label': label, 'type': 'ellipse'}
            self.addEllipse(x, y, a, b, color=color, border=border, thickness=thickness, opacity=opacity)
            nb = (fx - float(a) - th_half, fy - float(b) - th_half, fx + float(a) + th_half, fy + float(b) + th_half)
        else:
            h, u, v = geom['h'], geom['u'], geom['v']
            p1 = (x + u, y - h / 2)
            p2 = (x + v, y + h / 2)
            p3 = (x - u, y + h / 2)
            p4 = (x - v, y - h / 2)
            self.nodes[id] = {'points': [p1, p2, p3, p4], 'x': x, 'y': y, 'h': h, 'w': 2 * max(u, v), 'label': label, 'type': 'parallelogram'}
            self.addPolygon(self.nodes[id]['points'], color=color, border=border, thickness=thickness, opacity=opacity)
            pxs = [float(pt[0]) for pt in (p1, p2, p3, p4)]
            pys = [float(pt[1]) for pt in (p1, p2, p3, p4)]
            nb = (min(pxs) - th_half, min(pys) - th_half, max(pxs) + th_half, max(pys) + th_half)

        bx0, by0, bx1, by1 = nb
        if label is not None:
            if latex:
                self.addLaTeX(label, x, y, scale=(text_size) / 16, color=text_color)
            else:
                self.addText(label, x, y, color=text_color, size=text_size, style=text_style)
            tb0, tb1, tb2, tb3 = self._flowTextBounds(label, x, y, text_size, text_style=text_style, latex=latex)
            bx0, by0 = min(bx0, tb0), min(by0, tb1)
            bx1, by1 = max(bx1, tb2), max(by1, tb3)
        accent = border if (border and border != 'none') else color
        self._wrapFlowTooltip(start_idx, tooltip, default_header=label, latex_header=latex, accent_color=accent)
        self._recordStaticBounds(bx0, by0, bx1, by1)
        if self._elbow_records and self._batch_depth == 0:
            if self.solver == "milp":
                self._milp_dirty = True
            else:
                self._rebuildAllElbows()

    def _nodeBBox(self, node_id: str, pad: float = 0.0) -> tuple[float, float, float, float]:
        """Return ``(x0, y0, x1, y1)`` bounding box of ``node_id`` expanded by ``pad``."""
        node = self.nodes[node_id]
        cx, cy = float(node['x']), float(node['y'])
        ntype = node['type']
        if ntype == 'circle':
            hw = hh = float(node['r'])
        elif ntype == 'ellipse':
            hw, hh = float(node['a']), float(node['b'])
        else:
            hw, hh = float(node['w']) / 2.0, float(node['h']) / 2.0
        p = float(pad)
        return (cx - hw - p, cy - hh - p, cx + hw + p, cy + hh + p)

    def _getIntersectionWithContainer(self, node_id: str, theta: Number) -> Point:
        """Intersect a center ray with a node outline, including rounded corners."""
        theta = (theta + 90) % (360) - 90
        if node_id not in self.nodes:
            raise KeyError(f"node {node_id} does not exist")
        node = self.nodes[node_id]
        x, y = node['x'], node['y']
        ux, uy = np.cos(theta * np.pi / 180), np.sin(theta * np.pi / 180)

        if node['type'] == 'circle':
            r = node['r']
            x1, y1 = x + r * ux, y + r * uy
        elif node['type'] in ('rectangle', 'stadium'):
            h, w = node['h'], node['w']
            tx = (w / 2) / abs(ux) if abs(ux) > 1e-12 else np.inf
            ty = (h / 2) / abs(uy) if abs(uy) > 1e-12 else np.inf
            t = min(tx, ty)
            x1, y1 = x + t * ux, y + t * uy
            r = min(node.get('rx', 0), w / 2, h / 2)
            if r > 0:
                ix, iy = w / 2 - r, h / 2 - r
                dx, dy = x1 - x, y1 - y
                if abs(dx) > ix + 1e-9 and abs(dy) > iy + 1e-9:
                    ccx, ccy = x + np.sign(dx) * ix, y + np.sign(dy) * iy
                    fx, fy = x - ccx, y - ccy
                    b = fx * ux + fy * uy
                    t = -b + np.sqrt(max(b * b - (fx * fx + fy * fy - r * r), 0.0))
                    x1, y1 = x + t * ux, y + t * uy
        elif node['type'] == 'diamond':
            h, w = node['h'], node['w']
            t = 1.0 / (2.0 * abs(ux) / w + 2.0 * abs(uy) / h)
            x1, y1 = x + t * ux, y + t * uy
        elif node['type'] == 'ellipse':
            a, b = node['a'], node['b']
            r = a * b / np.hypot(b * ux, a * uy)
            x1, y1 = x + r * ux, y + r * uy
        elif node['type'] == 'parallelogram':
            points = node['points']
            (x1, y1) = self._computeInteresctionWithConvexPolygon(x, y, theta, points)
        else:
            raise ValueError(f"invalid node shape {node['type']}: supported node shapes are: circle, rectangle, stadium, diamond, ellipse, parallelogram")
        return (x1, y1)

    def addEdge(self, node1: str, node2: str, label: Any | None = None, curvature: Number = 0, color: Color | None = None, thickness: Number | None = None, dashed: bool = False, directed: Directed | None = None, opacity: Number = 1, text_color: Color | None = None, text_size: Number | None = None, text_style: str | None = None, latex: bool = False, *, arrow_size: Number | None = None, arrow_style: ArrowStyle | None = None, tooltip: str | tuple[str | None, str] | None = None) -> None:
        """Connect distinct nodes with a straight or quadratic curved edge.

        ``curvature`` offsets the control point from the center-to-center
        chord midpoint. Endpoints lie on the node outlines in the directions
        of that control point, then a new curve is drawn between them.
        ``directed`` defaults to ``style.directed`` (or ``False`` when unset).
        """
        self._requireNode(node1, node2)
        if node1 == node2:
            raise KeyError('can not add self edge using addEdge - use addSelfEdge instead')
        eff_directed: Directed = (False if self.style.directed is None else self.style.directed) if directed is None else directed
        color, thickness, text_color, text_size, arrow_size, arrow_style = self._edgeDefaults(color, thickness, text_color, text_size, arrow_size, arrow_style)
        gap = self.style.label_gap
        start_idx = len(self.contents)
        hit_w = max(12.0, float(thickness) + 8.0)
        pad_s = max(float(thickness), 3.0)

        (x1, y1) = (self.nodes[node1]['x'], self.nodes[node1]['y'])
        (x2, y2) = (self.nodes[node2]['x'], self.nodes[node2]['y'])
        pair_key = (node1, node2) if node1 < node2 else (node2, node1)
        prior_pair = self._pair_edge_curvatures.setdefault(pair_key, [])
        eff_curv = float(curvature)
        if any(abs(eff_curv - pc) < 12.0 for _, _, pc in prior_pair):
            if abs(eff_curv) > 1e-6 and all(abs(-eff_curv - pc) >= 12.0 for _, _, pc in prior_pair):
                eff_curv = -eff_curv
            else:
                for cand_c in (36.0, -36.0, 64.0, -64.0, 92.0, -92.0):
                    if all(abs(cand_c - pc) >= 12.0 for _, _, pc in prior_pair):
                        eff_curv = cand_c
                        break
        prior_pair.append((node1, node2, eff_curv))

        if abs(eff_curv) <= 1e-9:
            theta = self._getRot(x1, y1, x2, y2)
            (a1, b1) = self._getIntersectionWithContainer(node1, theta)
            (a2, b2) = self._getIntersectionWithContainer(node2, 180 + theta)
            seg_len = float(math.hypot(float(a2) - float(a1), float(b2) - float(b1)))
            eff_label = self._compactEdgeLabelForSpan(label, seg_len - 8.0, text_size, text_style, latex)
            prior_segs_snap = list(self._static_edge_segs)
            self._static_edge_segs.append(((float(a1), float(b1)), (float(a2), float(b2))))
            self.addLine(a1, b1, a2, b2, color, thickness, dashed, eff_directed, opacity, None, text_color, text_size, text_style, arrow_size, latex, arrow_style=arrow_style, label_gap=gap)
            bx0, by0 = min(float(a1), float(a2)) - pad_s, min(float(b1), float(b2)) - pad_s
            bx1, by1 = max(float(a1), float(a2)) + pad_s, max(float(b1), float(b2)) + pad_s
            if eff_label is not None:
                rot = theta if -90 < theta < 90 else theta - 180
                ux, uy = float(np.sin(np.deg2rad(rot))), float(-np.cos(np.deg2rad(rot)))
                g_px = float(text_size) * float(gap)
                node_boxes = [self._nodeBBox(nid, 3.0) for nid in self.nodes]
                soft_node_boxes = [self._nodeBBox(nid, 10.0) for nid in self.nodes]
                group_borders = self._groupBorderSegments()
                if self._groups:
                    for g in self._groups:
                        hb = g.get("header_box")
                        if hb is not None:
                            node_boxes.append((hb[0] - 2.0, hb[1] - 2.0, hb[2] + 2.0, hb[3] + 2.0))
                            soft_node_boxes.append((hb[0] - 6.0, hb[1] - 6.0, hb[2] + 6.0, hb[3] + 6.0))
                base_tc = [0.5, 0.34, 0.66, 0.24, 0.76] if seg_len >= 64.0 else ([0.5, 0.32, 0.68] if seg_len >= 40.0 else [0.5])
                t_cands = tuple(self._segmentWallSplitFracs((float(a1), float(b1)), (float(a2), float(b2)), base_tc))
                best_sl: tuple[float, float, str, tuple[float, float, float, float]] | None = None
                best_s_score = float("inf")
                for tf in t_cands:
                    px_s = float(a1) + tf * (float(a2) - float(a1))
                    py_s = float(b1) + tf * (float(b2) - float(b1))
                    for s_mult, b_mode, side_pen in ((1.0, "text-top", 0.0), (-1.0, "hanging", 24.0)):
                        lx_s = px_s + s_mult * g_px * ux
                        ly_s = py_s + s_mult * g_px * uy
                        tb_s = self._flowTextBounds(
                            eff_label, lx_s, ly_s, text_size, rotation=rot, anchor="middle",
                            baseline="auto" if b_mode == "text-top" else b_mode, text_style=text_style, latex=latex
                        )
                        pad_tb = (tb_s[0] - 2.5, tb_s[1] - 2.0, tb_s[2] + 2.5, tb_s[3] + 2.0)
                        sc_s = side_pen + 34.0 * abs(tf - 0.5)
                        for plb in self._static_label_boxes:
                            ov_l = self._boxOverlapArea(pad_tb, plb)
                            if ov_l > 0.0:
                                sc_s += 9000.0 + 25.0 * ov_l
                        for nb in node_boxes:
                            ov_n = self._boxOverlapArea(pad_tb, nb)
                            if ov_n > 0.0:
                                sc_s += 2800.0 + 14.0 * ov_n
                        for snb in soft_node_boxes:
                            ov_sn = self._boxOverlapArea(tb_s, snb)
                            if ov_sn > 0.0:
                                sc_s += 70.0 + 1.2 * ov_sn
                        for qa, qb in prior_segs_snap:
                            if self._segHitsBox(qa, qb, pad_tb):
                                sc_s += 650.0
                        for ga, gb in group_borders:
                            if self._segHitsBox(ga, gb, tb_s):
                                sc_s += 1150.0
                            elif self._segHitsBox(ga, gb, pad_tb):
                                sc_s += 360.0
                        if sc_s < best_s_score:
                            best_s_score = sc_s
                            best_sl = (lx_s, ly_s, b_mode, tb_s)
                assert best_sl is not None
                lx, ly, b_mode, tb = best_sl
                lbl_idx = len(self.contents)
                if latex:
                    self.addLaTeX(eff_label, lx, ly, scale=text_size / 16, rot=rot, baseline=b_mode, anchor="middle", color=text_color)
                else:
                    self.addText(eff_label, lx, ly, text_color, rot, "auto" if b_mode == "text-top" else b_mode, "middle", text_size, text_style)
                    self._applyEdgeLabelHalo(lbl_idx)
                self._static_label_boxes.append(tb)
                bx0, by0, bx1, by1 = min(bx0, tb[0]), min(by0, tb[1]), max(bx1, tb[2]), max(by1, tb[3])
            hit_el = f'<line x1="{a1:.2f}" y1="{b1:.2f}" x2="{a2:.2f}" y2="{b2:.2f}" stroke="#000000" stroke-opacity="0" stroke-width="{hit_w:.1f}" fill="none"/>'
        else:
            (cx, cy) = self._getControlPoint(x1, y1, x2, y2, eff_curv)
            (a1, b1) = self._getIntersectionWithContainer(node1, self._getRot(x1, y1, cx, cy))
            (a2, b2) = self._getIntersectionWithContainer(node2, self._getRot(x2, y2, cx, cy))
            prior_segs_snap = list(self._static_edge_segs)
            n_chords = 6
            prev_qp = (float(a1), float(b1))
            for k_c in range(1, n_chords + 1):
                tc = k_c / n_chords
                mtc = 1.0 - tc
                qpx = mtc * mtc * float(a1) + 2.0 * mtc * tc * float(cx) + tc * tc * float(a2)
                qpy = mtc * mtc * float(b1) + 2.0 * mtc * tc * float(cy) + tc * tc * float(b2)
                self._static_edge_segs.append((prev_qp, (qpx, qpy)))
                prev_qp = (qpx, qpy)
            self._strokeSegments([[(a1, b1), (cx, cy), (a2, b2)]], color, thickness, False, 'none', opacity, eff_directed, dashed, arrow_size, arrow_style)
            qb0, qb1, qb2, qb3 = self._quadBounds((a1, b1), (cx, cy), (a2, b2))
            bx0, by0, bx1, by1 = qb0 - pad_s, qb1 - pad_s, qb2 + pad_s, qb3 + pad_s
            if label is not None:
                nx, ny = self._perpUnit(a1, b1, a2, b2)
                offset = (cx - (a1 + a2) / 2) * nx + (cy - (b1 + b2) / 2) * ny
                out_side = 1.0 if offset >= 0 else -1.0
                extra = float(text_size) * float(gap)
                node_boxes = [self._nodeBBox(nid, 3.0) for nid in self.nodes]
                group_borders = self._groupBorderSegments()
                if self._groups:
                    for g in self._groups:
                        hb = g.get("header_box")
                        if hb is not None:
                            node_boxes.append((hb[0] - 2.0, hb[1] - 2.0, hb[2] + 2.0, hb[3] + 2.0))
                best_cl: tuple[float, float, float, str, tuple[float, float, float, float]] | None = None
                best_c_score = float("inf")
                for t_param in (0.5, 0.30, 0.70, 0.22, 0.78):
                    mt = 1.0 - t_param
                    bx_t = mt * mt * float(a1) + 2.0 * mt * t_param * float(cx) + t_param * t_param * float(a2)
                    by_t = mt * mt * float(b1) + 2.0 * mt * t_param * float(cy) + t_param * t_param * float(b2)
                    tx_d = 2.0 * mt * (float(cx) - float(a1)) + 2.0 * t_param * (float(a2) - float(cx))
                    ty_d = 2.0 * mt * (float(cy) - float(b1)) + 2.0 * t_param * (float(b2) - float(cy))
                    t_len = math.hypot(tx_d, ty_d)
                    if t_len < 1e-6:
                        alpha_t = self._getRot(a1, b1, a2, b2)
                        pnx, pny = float(nx), float(ny)
                    else:
                        alpha_t = math.degrees(math.atan2(ty_d, tx_d))
                        # Unit normal aligned with chord _perpUnit direction
                        cand_nx, cand_ny = ty_d / t_len, -tx_d / t_len
                        if cand_nx * float(nx) + cand_ny * float(ny) < 0:
                            cand_nx, cand_ny = -cand_nx, -cand_ny
                        pnx, pny = cand_nx, cand_ny
                    rot_t = alpha_t if -90 < alpha_t < 90 else (alpha_t - 180 if alpha_t >= 90 else alpha_t + 180)
                    ux, uy = float(np.sin(np.deg2rad(rot_t))), float(-np.cos(np.deg2rad(rot_t)))
                    for s_mult, side_pen in ((out_side, 0.0), (-out_side, 95.0)):
                        ox, oy = s_mult * pnx, s_mult * pny
                        b_mode = "text-top" if ox * ux + oy * uy > 0 else "hanging"
                        lx_c = bx_t + ox * extra
                        ly_c = by_t + oy * extra
                        tb_c = self._flowTextBounds(
                            label, lx_c, ly_c, text_size, rotation=rot_t, anchor="middle", baseline=b_mode, text_style=text_style, latex=latex
                        )
                        pad_tb = (tb_c[0] - 2.5, tb_c[1] - 2.0, tb_c[2] + 2.5, tb_c[3] + 2.0)
                        sc_c = side_pen + 38.0 * abs(t_param - 0.5)
                        for plb in self._static_label_boxes:
                            ov_l = self._boxOverlapArea(pad_tb, plb)
                            if ov_l > 0.0:
                                sc_c += 9000.0 + 25.0 * ov_l
                        for nb in node_boxes:
                            ov_n = self._boxOverlapArea(pad_tb, nb)
                            if ov_n > 0.0:
                                sc_c += 2800.0 + 14.0 * ov_n
                        for qa, qb in prior_segs_snap:
                            if self._segHitsBox(qa, qb, pad_tb):
                                sc_c += 650.0
                        for ga, gb in group_borders:
                            if self._segHitsBox(ga, gb, tb_c):
                                sc_c += 1150.0
                            elif self._segHitsBox(ga, gb, pad_tb):
                                sc_c += 360.0
                        if sc_c < best_c_score:
                            best_c_score = sc_c
                            best_cl = (lx_c, ly_c, rot_t, b_mode, tb_c)
                assert best_cl is not None
                lx, ly, rot, b_mode, tb = best_cl
                lbl_idx = len(self.contents)
                if latex:
                    self.addLaTeX(label, lx, ly, scale=(text_size) / 16, rot=rot, baseline=b_mode, anchor="middle", color=text_color)
                else:
                    self.addText(label, lx, ly, text_color, rot, "auto" if b_mode == "text-top" else b_mode, "middle", text_size, text_style)
                    self._applyEdgeLabelHalo(lbl_idx)
                self._static_label_boxes.append(tb)
                bx0, by0, bx1, by1 = min(bx0, tb[0]), min(by0, tb[1]), max(bx1, tb[2]), max(by1, tb[3])
            hit_el = f'<path d="M{a1:.2f} {b1:.2f} Q{cx:.2f} {cy:.2f} {a2:.2f} {b2:.2f}" stroke="#000000" stroke-opacity="0" stroke-width="{hit_w:.1f}" fill="none"/>'
        self._wrapFlowTooltip(start_idx, tooltip, default_header=label, latex_header=latex, accent_color=color, hit_element=hit_el)
        self._recordStaticBounds(bx0, by0, bx1, by1)
        if self._elbow_records and self._batch_depth == 0:
            self._syncElbowMarkupAndLabels()

    def addSelfEdge(self, node: str, theta1: Number = 60, theta2: Number = 120, curvature: Number | None = None, label: Any | None = None, color: Color | None = None, thickness: Number | None = None, dashed: bool = False, directed: Directed | None = None, opacity: Number = 1, text_color: Color | None = None, text_size: Number | None = None, text_style: str | None = None, arrow_size: Number | None = None, latex: bool = False, *, port: Port | None = None, arrow_style: ArrowStyle | None = None, tooltip: str | tuple[str | None, str] | None = None) -> None:
        """Add a self-loop leaving ``node`` at angle ``theta1`` and returning at ``theta2`` (or centered on ``port='N'|'S'|'E'|'W'``)."""
        self._requireNode(node)
        if port is not None:
            p_up = port.upper()
            if p_up == "N":
                theta1, theta2 = -120, -60
            elif p_up == "S":
                theta1, theta2 = 60, 120
            elif p_up == "E":
                theta1, theta2 = -30, 30
            elif p_up == "W":
                theta1, theta2 = 150, 210
            else:
                raise ValueError(f"invalid port {port!r}: supported ports are N, S, E, W")
        eff_directed: Directed = (False if self.style.directed is None else self.style.directed) if directed is None else directed
        color, thickness, text_color, text_size, arrow_size, arrow_style = self._edgeDefaults(color, thickness, text_color, text_size, arrow_size, arrow_style)
        size = abs(self.style.self_loop_size if curvature is None else curvature)
        start_idx = len(self.contents)

        u1 = np.array([np.cos(np.deg2rad(theta1)), np.sin(np.deg2rad(theta1))])
        u2 = np.array([np.cos(np.deg2rad(theta2)), np.sin(np.deg2rad(theta2))])
        bisector = u1 + u2
        spread = float(np.hypot(*bisector))
        if spread < 1e-6:
            mid = np.deg2rad((theta1 + theta2) / 2)
            out = np.array([np.cos(mid), np.sin(mid)])
        else:
            out = bisector / spread

        node_d = self.nodes[node]
        ntype = node_d["type"]
        ang_diff = abs(((float(theta2) - float(theta1) + 180.0) % 360.0) - 180.0)
        if ntype != "circle" and 1e-3 < ang_diff <= 105.0 and (abs(float(out[0])) >= 0.985 or abs(float(out[1])) >= 0.985):
            half_ang_rad = math.radians(min(40.0, 0.5 * ang_diff))
            if abs(float(out[1])) >= 0.985:
                c_port = "N" if float(out[1]) < 0 else "S"
                if ntype == "parallelogram":
                    p1_p, p2_p, p3_p, p4_p = node_d["points"]
                    if c_port == "N":
                        cx_f = 0.5 * (float(p4_p[0]) + float(p1_p[0]))
                        hw_f = 0.36 * abs(float(p1_p[0]) - float(p4_p[0]))
                    else:
                        cx_f = 0.5 * (float(p3_p[0]) + float(p2_p[0]))
                        hw_f = 0.36 * abs(float(p2_p[0]) - float(p3_p[0]))
                elif ntype in ("rectangle", "stadium"):
                    cx_f = float(node_d["x"])
                    rx_c = (
                        0.5 * min(float(node_d["w"]), float(node_d["h"]))
                        if ntype == "stadium"
                        else min(float(node_d.get("rx", 0.0)), 0.5 * float(node_d["w"]))
                    )
                    hw_f = max(8.0, 0.5 * float(node_d["w"]) - 0.75 * rx_c)
                else:
                    cx_f = float(node_d["x"])
                    w_eff = float(node_d["w"] if ntype == "diamond" else 2.0 * node_d["a"])
                    hw_f = 0.34 * w_eff
                dx_nat = 0.5 * float(node_d["h"]) * math.tan(half_ang_rad)
                dx_loop = min(hw_f, max(8.5, dx_nat))
                x_1, x_2 = (cx_f - dx_loop, cx_f + dx_loop) if float(u1[0]) <= float(u2[0]) else (cx_f + dx_loop, cx_f - dx_loop)
                p1 = np.array(self._portPointAtTransverse(node, c_port, x_1), dtype=float)
                p2 = np.array(self._portPointAtTransverse(node, c_port, x_2), dtype=float)
            else:
                c_port = "E" if float(out[0]) > 0 else "W"
                cy_f = float(node_d["y"])
                if ntype == "parallelogram":
                    hh_f = 0.36 * float(node_d["h"])
                elif ntype == "rectangle":
                    rx_c = min(float(node_d.get("rx", 0.0)), 0.5 * float(node_d["h"]))
                    hh_f = max(7.0, 0.5 * float(node_d["h"]) - 0.75 * rx_c)
                elif ntype == "stadium":
                    hh_f = 0.34 * float(node_d["h"])
                else:
                    h_eff = float(node_d["h"] if ntype == "diamond" else 2.0 * node_d["b"])
                    hh_f = 0.34 * h_eff
                dy_nat = 0.5 * float(node_d["h"]) * math.tan(half_ang_rad)
                dy_loop = min(hh_f, max(7.5, dy_nat))
                y_1, y_2 = (cy_f - dy_loop, cy_f + dy_loop) if float(u1[1]) <= float(u2[1]) else (cy_f + dy_loop, cy_f - dy_loop)
                p1 = np.array(self._portPointAtTransverse(node, c_port, y_1), dtype=float)
                p2 = np.array(self._portPointAtTransverse(node, c_port, y_2), dtype=float)
        else:
            p1 = np.array(self._getIntersectionWithContainer(node, theta1), dtype=float)
            p2 = np.array(self._getIntersectionWithContainer(node, theta2), dtype=float)

        L = size / (0.75 * max(spread, 0.5))
        c1, c2 = p1 + L * u1, p2 + L * u2
        self._strokeSegments([[tuple(p1), tuple(c1), tuple(c2), tuple(p2)]], color, thickness, False, 'none', opacity, eff_directed, dashed, arrow_size, arrow_style)

        ts = np.linspace(0.0, 1.0, 21)[:, None]
        mts = 1.0 - ts
        curve_pts = (mts ** 3) * p1 + 3.0 * (mts ** 2) * ts * c1 + 3.0 * mts * (ts ** 2) * c2 + (ts ** 3) * p2
        for ca, cb in zip(curve_pts[::4][:-1], curve_pts[::4][1:]):
            self._static_edge_segs.append(((float(ca[0]), float(ca[1])), (float(cb[0]), float(cb[1]))))
        pad_s = max(float(thickness), 3.0)
        bx0, by0 = float(np.min(curve_pts[:, 0])) - pad_s, float(np.min(curve_pts[:, 1])) - pad_s
        bx1, by1 = float(np.max(curve_pts[:, 0])) + pad_s, float(np.max(curve_pts[:, 1])) + pad_s

        if label is not None:
            apex = 0.125 * p1 + 0.375 * c1 + 0.375 * c2 + 0.125 * p2
            lx, ly = apex + out * (text_size * self.style.label_gap + thickness / 2)
            if abs(out[1]) >= abs(out[0]):
                anchor: TextAnchor = 'middle'
                baseline, latex_baseline = ('auto', 'text-top') if out[1] < 0 else ('hanging', 'hanging')
            else:
                anchor = 'start' if out[0] > 0 else 'end'
                baseline = latex_baseline = 'middle'
            lbl_idx = len(self.contents)
            if latex:
                self.addLaTeX(label, lx, ly, scale=text_size / 16, baseline=latex_baseline, anchor=anchor, color=text_color)
            else:
                self.addText(label, lx, ly, text_color, baseline=baseline, anchor=anchor, size=text_size, style=text_style)
                self._applyEdgeLabelHalo(lbl_idx)
            tb = self._flowTextBounds(label, float(lx), float(ly), text_size, anchor=anchor, baseline=baseline, text_style=text_style, latex=latex)
            self._static_label_boxes.append(tb)
            bx0, by0, bx1, by1 = min(bx0, tb[0]), min(by0, tb[1]), max(bx1, tb[2]), max(by1, tb[3])
        hit_w = max(12.0, float(thickness) + 8.0)
        hit_el = f'<path d="M{p1[0]:.2f} {p1[1]:.2f} C{c1[0]:.2f} {c1[1]:.2f} {c2[0]:.2f} {c2[1]:.2f} {p2[0]:.2f} {p2[1]:.2f}" stroke="#000000" stroke-opacity="0" stroke-width="{hit_w:.1f}" fill="none"/>'
        self._wrapFlowTooltip(start_idx, tooltip, default_header=label, latex_header=latex, accent_color=color, hit_element=hit_el)
        self._recordStaticBounds(bx0, by0, bx1, by1)
        if self._elbow_records and self._batch_depth == 0:
            self._syncElbowMarkupAndLabels()

    # ------------------------------------------------------------------ #
    # Elbow (orthogonal) edges — obstacle-aware routing & port spreading
    # ------------------------------------------------------------------ #

    _PORT_DIRS = {'E': (1, 0), 'S': (0, 1), 'W': (-1, 0), 'N': (0, -1)}
    _PORT_ANGLES = {'E': 0, 'S': 90, 'W': 180, 'N': 270}

    def getPort(self, node: str, port: Port) -> Point:
        """Return a canvas-space boundary point on port N/S/E/W."""
        if node not in self.nodes:
            raise KeyError(f'node {node} does not exist')
        port_u = port.upper()
        if port_u not in self._PORT_ANGLES:
            raise ValueError(f"invalid port {port_u!r}: supported ports are N, S, E, W")
        (px, py) = self._getIntersectionWithContainer(node, self._PORT_ANGLES[port_u])
        return (float(px), float(py))

    def _portPointWithSlot(self, node_id: str, port: str, slot_idx: int, slot_count: int) -> Point:
        """Return an outline attachment point spread cleanly across ``port`` when shared by multiple edges."""
        if slot_count <= 1:
            return self.getPort(node_id, port)  # type: ignore[arg-type]
        node = self.nodes[node_id]
        ntype = node['type']
        px, py = self.getPort(node_id, port)  # type: ignore[arg-type]

        # Semicircular caps of a stadium node: place slots directly along the circular arc!
        if ntype == 'stadium':
            h_s, w_s = float(node['h']), float(node['w'])
            cx_s, cy_s = float(node['x']), float(node['y'])
            if port in ('E', 'W') and w_s >= h_s - 1e-6:
                r_cap = 0.5 * h_s
                span_y = min(0.66 * r_cap, max(5.5 * (slot_count - 1), 0.32 * (slot_count - 1) * r_cap))
                frac = -1.0 + 2.0 * (slot_idx / (slot_count - 1))
                dy = frac * span_y
                dx_cap = (0.5 * w_s - r_cap) + math.sqrt(max(r_cap * r_cap - dy * dy, 0.0))
                sgn = 1.0 if port == 'E' else -1.0
                return (cx_s + sgn * dx_cap, cy_s + dy)
            if port in ('N', 'S') and h_s > w_s + 1e-6:
                r_cap = 0.5 * w_s
                span_x = min(0.66 * r_cap, max(5.5 * (slot_count - 1), 0.32 * (slot_count - 1) * r_cap))
                frac = -1.0 + 2.0 * (slot_idx / (slot_count - 1))
                dx = frac * span_x
                dy_cap = (0.5 * h_s - r_cap) + math.sqrt(max(r_cap * r_cap - dx * dx, 0.0))
                sgn = 1.0 if port == 'S' else -1.0
                return (cx_s + dx, cy_s + sgn * dy_cap)

        if ntype in ('rectangle', 'stadium'):
            rx = float(node.get('rx', 0.0))
            flat_half = (
                max(5.5, float(node['h']) / 2.0 - 0.80 * rx)
                if port in ('E', 'W')
                else max(5.5, float(node['w']) / 2.0 - 0.80 * rx)
            )
            min_half_need = min(0.82 * flat_half, 5.2 * (slot_count - 1))
            span_px = max(min_half_need, min(0.72, 0.28 * (slot_count - 1)) * flat_half)
            frac = -1.0 + 2.0 * (slot_idx / (slot_count - 1))
            if port in ('E', 'W'):
                return (px, py + frac * span_px)
            return (px + frac * span_px, py)

        if ntype == 'parallelogram':
            p1_p, p2_p, p3_p, p4_p = node['points']
            frac = -1.0 + 2.0 * (slot_idx / (slot_count - 1))
            if port in ('E', 'W'):
                h_p = float(node['h'])
                half_span = min(
                    0.36 * h_p,
                    max(6.5 * (slot_count - 1), 0.30 * (slot_count - 1) * (0.5 * h_p)),
                )
                return self._portPointAtTransverse(node_id, port, float(node['y']) + frac * half_span)
            if port == 'N':
                mx_f = 0.5 * (float(p4_p[0]) + float(p1_p[0]))
                w_f = abs(float(p1_p[0]) - float(p4_p[0]))
            else:
                mx_f = 0.5 * (float(p3_p[0]) + float(p2_p[0]))
                w_f = abs(float(p2_p[0]) - float(p3_p[0]))
            half_span = min(
                0.38 * w_f,
                max(6.5 * (slot_count - 1), 0.28 * (slot_count - 1) * (0.5 * w_f)),
            )
            return self._portPointAtTransverse(node_id, port, mx_f + frac * half_span)

        # Curved or skew shapes: adapt angular spread to node radius/width so small circles separate >= 11px
        # while large circles/ellipses stay neatly clustered near the cardinal pole.
        face_span = float(node['h']) if port in ('E', 'W') else float(node['w'])
        eff_r = max(6.0, 0.5 * face_span)
        target_half_px = min(0.68 * eff_r, max(5.8 * (slot_count - 1), 0.22 * (slot_count - 1) * eff_r))
        half_deg = min(40.0, max(10.5 * min(slot_count - 1, 3), math.degrees(math.asin(min(0.92, target_half_px / eff_r)))))
        frac = -1.0 + 2.0 * (slot_idx / (slot_count - 1))
        base_ang = float(self._PORT_ANGLES[port])
        if port == 'E':
            ang = base_ang + half_deg * frac
        elif port == 'W':
            ang = base_ang - half_deg * frac
        elif port == 'S':
            ang = base_ang - half_deg * frac
        else:  # 'N'
            ang = base_ang + half_deg * frac
        ix, iy = self._getIntersectionWithContainer(node_id, ang)
        return (float(ix), float(iy))

    def _autoPorts(self, node1: str, node2: str) -> tuple[str, str]:
        """Choose facing cardinal ports along the dominant center displacement."""
        dx = self.nodes[node2]['x'] - self.nodes[node1]['x']
        dy = self.nodes[node2]['y'] - self.nodes[node1]['y']
        if dx < 0 and abs(dy) >= 0.5 * abs(dx):
            return ('S', 'N') if dy >= 0 else ('N', 'S')
        if abs(dx) >= abs(dy):
            return ('E', 'W') if dx >= 0 else ('W', 'E')
        return ('S', 'N') if dy >= 0 else ('N', 'S')

    @staticmethod
    def _portFacing(px: Number, py: Number, qx: Number, qy: Number) -> str:
        """Return the cardinal side at p that most directly faces q."""
        dx, dy = qx - px, qy - py
        if abs(dx) >= abs(dy):
            return 'E' if dx >= 0 else 'W'
        return 'S' if dy >= 0 else 'N'

    @staticmethod
    def _segHitsBox(p1: Point, p2: Point, box: tuple[float, float, float, float]) -> bool:
        """Return True if segment ``p1 -> p2`` passes through the interior of ``box``."""
        bx0, by0, bx1, by1 = box
        bx0 += 1e-5
        by0 += 1e-5
        bx1 -= 1e-5
        by1 -= 1e-5
        if bx0 >= bx1 or by0 >= by1:
            return False
        x1, y1 = float(p1[0]), float(p1[1])
        x2, y2 = float(p2[0]), float(p2[1])
        if abs(y1 - y2) < 1e-6:
            y = 0.5 * (y1 + y2)
            if not (by0 < y < by1):
                return False
            return max(min(x1, x2), bx0) < min(max(x1, x2), bx1)
        if abs(x1 - x2) < 1e-6:
            x = 0.5 * (x1 + x2)
            if not (bx0 < x < bx1):
                return False
            return max(min(y1, y2), by0) < min(max(y1, y2), by1)
        # General Liang-Barsky clip test for non-orthogonal segments.
        dx, dy = x2 - x1, y2 - y1
        t0, t1 = 0.0, 1.0
        for p_val, q_val in ((-dx, x1 - bx0), (dx, bx1 - x1), (-dy, y1 - by0), (dy, by1 - y1)):
            if abs(p_val) < 1e-12:
                if q_val <= 0:
                    return False
            else:
                r = q_val / p_val
                if p_val < 0:
                    if r > t1:
                        return False
                    if r > t0:
                        t0 = r
                else:
                    if r < t0:
                        return False
                    if r < t1:
                        t1 = r
        return t0 < t1

    @staticmethod
    def _collinearOverlapLen(
        a1: Point,
        a2: Point,
        b1: Point,
        b2: Point,
        tol: float = 10.0,
    ) -> float:
        """Return parallel overlap length if two axis-aligned segments run within ``tol`` of each other."""
        ax1, ay1, ax2, ay2 = float(a1[0]), float(a1[1]), float(a2[0]), float(a2[1])
        bx1, by1, bx2, by2 = float(b1[0]), float(b1[1]), float(b2[0]), float(b2[1])
        if abs(ay1 - ay2) < 1e-5 and abs(by1 - by2) < 1e-5 and abs(ay1 - by1) < tol:
            ov = min(max(ax1, ax2), max(bx1, bx2)) - max(min(ax1, ax2), min(bx1, bx2))
            return max(0.0, ov)
        if abs(ax1 - ax2) < 1e-5 and abs(bx1 - bx2) < 1e-5 and abs(ax1 - bx1) < tol:
            ov = min(max(ay1, ay2), max(by1, by2)) - max(min(ay1, ay2), min(by1, by2))
            return max(0.0, ov)
        return 0.0

    def _compactEdgeLabelForSpan(
        self,
        label: Any | None,
        avail_w: float,
        text_size: Number,
        text_style: str | None = None,
        latex: bool = False,
    ) -> Any | None:
        """Balanced-wrap a multi-word single-line edge label onto 2 lines when wider than ``avail_w``."""
        if label is None or latex or not isinstance(label, str) or "\n" in label:
            return label
        s_lbl = label.strip()
        if " " not in s_lbl or avail_w <= 20.0:
            return label
        lw, _ = self._measureEdgeLabelSpan(s_lbl, text_size, text_style, False)
        if lw <= avail_w + 2.0:
            return label
        font = self.default_font
        size = float(text_size)
        bold, italic = is_bold(None), is_italic(text_style)
        target_w = max(avail_w, 0.54 * lw)
        wrapped = _wrap_text_math_aware(s_lbl, size, target_w, font, bold, italic)
        if 2 <= len(wrapped) <= 2:
            new_w = max(_measure_text_width(ln, size, font, bold, italic) for ln in wrapped)
            if new_w < lw * 0.82:
                return "\n".join(wrapped)
        return label

    def _priorElbowSegments(self, exclude_idx: int | None = None) -> list[tuple[Point, Point]]:
        """Collect routed segments from static edges and earlier elbow edges for channel separation."""
        segs: list[tuple[Point, Point]] = list(self._static_edge_segs)
        for rec in self._elbow_records:
            if exclude_idx is not None and rec.get("idx") == exclude_idx:
                continue
            segs.extend(rec.get("segments", ()))
        return segs

    def _extraRouteObstacleBoxes(
        self,
        node1: str,
        node2: str,
        pad: float,
        *,
        include_group_bodies: bool = True,
        probe_pts: Sequence[Point] = (),
    ) -> list[tuple[float, float, float, float]]:
        """Return group/swimlane header boxes and non-member subgraph boxes to avoid during routing."""
        if not self._groups:
            return []
        nb1 = self._nodeBBox(node1, pad=0.0)
        nb2 = self._nodeBBox(node2, pad=0.0)
        hp = min(max(0.0, float(pad)), 4.0)
        gp = min(max(0.0, float(pad)), 6.0)
        out: list[tuple[float, float, float, float]] = []

        def _pt_in(pt: Point, bx: tuple[float, float, float, float]) -> bool:
            """Return True when ``pt`` lies inside ``bx`` (within a 1 px tolerance)."""
            return (bx[0] - 1.0 <= float(pt[0]) <= bx[2] + 1.0) and (bx[1] - 1.0 <= float(pt[1]) <= bx[3] + 1.0)

        for g in self._groups:
            hbox = g.get("header_box")
            if hbox is not None:
                eh = (hbox[0] - hp, hbox[1] - hp, hbox[2] + hp, hbox[3] + hp)
                if (
                    self._boxOverlapArea(nb1, eh) <= 0.0
                    and self._boxOverlapArea(nb2, eh) <= 0.0
                    and not any(_pt_in(pt, eh) for pt in probe_pts)
                ):
                    out.append(eh)
            if include_group_bodies and g.get("avoid_non_members", False):
                members = g["members"]
                if node1 not in members and node2 not in members:
                    gbox = g["box"]
                    eg = (gbox[0] - gp, gbox[1] - gp, gbox[2] + gp, gbox[3] + gp)
                    if (
                        self._boxOverlapArea(nb1, eg) <= 0.0
                        and self._boxOverlapArea(nb2, eg) <= 0.0
                        and not any(_pt_in(pt, eg) for pt in probe_pts)
                    ):
                        out.append(eg)
        return out

    def _routeHitsObstacles(
        self,
        points: Sequence[Point],
        node1: str,
        node2: str,
        clearance: float,
        prior_segs: Sequence[tuple[Point, Point]] = (),
    ) -> bool:
        """Return True if ``points`` intersects any node obstacle or overlaps an existing collinear trunk."""
        if len(points) < 2:
            return False
        other_boxes = [self._nodeBBox(nid, pad=clearance) for nid in self.nodes if nid not in (node1, node2)]
        if self._groups:
            other_boxes.extend(
                self._extraRouteObstacleBoxes(
                    node1, node2, pad=clearance, include_group_bodies=True, probe_pts=(points[0], points[-1])
                )
            )
        self_box1 = self._nodeBBox(node1, pad=-1.5)
        self_box2 = self._nodeBBox(node2, pad=-1.5)
        n_seg = len(points) - 1
        for i in range(n_seg):
            pa, pb = points[i], points[i + 1]
            for box in other_boxes:
                if self._segHitsBox(pa, pb, box):
                    return True
            if i > 0 and self._segHitsBox(pa, pb, self_box1):
                return True
            if i < n_seg - 1 and self._segHitsBox(pa, pb, self_box2):
                return True
            if prior_segs:
                for qa, qb in prior_segs:
                    if self._collinearOverlapLen(pa, pb, qa, qb, tol=10.0) > 4.0:
                        return True
        return False

    @staticmethod
    def _countRouteCrossings(
        points: Sequence[Point],
        prior_segs: Sequence[tuple[Point, Point]],
    ) -> int:
        """Count perpendicular interior crossings between axis-aligned ``points`` segments and ``prior_segs``."""
        if len(points) < 2 or not prior_segs:
            return 0
        crossings = 0
        for pa, pb in zip(points[:-1], points[1:]):
            ax0, ay0 = float(pa[0]), float(pa[1])
            ax1, ay1 = float(pb[0]), float(pb[1])
            a_horiz = abs(ay0 - ay1) < 1e-5
            a_vert = abs(ax0 - ax1) < 1e-5
            if not (a_horiz or a_vert):
                continue
            for qa, qb in prior_segs:
                bx0, by0 = float(qa[0]), float(qa[1])
                bx1, by1 = float(qb[0]), float(qb[1])
                if a_horiz and abs(bx0 - bx1) < 1e-5:
                    x_lo, x_hi = min(ax0, ax1), max(ax0, ax1)
                    y_lo, y_hi = min(by0, by1), max(by0, by1)
                    if (x_lo + 1.5 < bx0 < x_hi - 1.5) and (y_lo + 1.5 < ay0 < y_hi - 1.5):
                        crossings += 1
                elif a_vert and abs(by0 - by1) < 1e-5:
                    x_lo, x_hi = min(bx0, bx1), max(bx0, bx1)
                    y_lo, y_hi = min(ay0, ay1), max(ay0, ay1)
                    if (x_lo + 1.5 < ax0 < x_hi - 1.5) and (y_lo + 1.5 < by0 < y_hi - 1.5):
                        crossings += 1
        return crossings

    def _priorSegmentsForPortPair(
        self,
        node1: str,
        fp: str,
        node2: str,
        tp: str,
        exclude_idx: int | None = None,
    ) -> tuple[list[tuple[Point, Point]], int]:
        """Return ``(prior_segs_excluding_shared_face_stubs, shared_face_count)`` for candidate evaluation."""
        segs: list[tuple[Point, Point]] = list(self._static_edge_segs)
        shared = 0
        for rec in self._elbow_records:
            if exclude_idx is not None and rec.get("idx") == exclude_idx:
                continue
            r_segs = list(rec.get("segments", ()))
            if not r_segs:
                continue
            if rec.get("auto_ports", False):
                drop_first = (rec["node1"], rec["from_port"]) in ((node1, fp), (node2, tp))
                drop_last = (rec["node2"], rec["to_port"]) in ((node1, fp), (node2, tp))
                if drop_first:
                    shared += 1
                if drop_last:
                    shared += 1
                if drop_first and drop_last:
                    r_segs = r_segs[1:-1] if len(r_segs) > 2 else []
                elif drop_first:
                    r_segs = r_segs[1:]
                elif drop_last:
                    r_segs = r_segs[:-1]
            segs.extend(r_segs)
        return segs, shared

    def _prospectiveSlot(
        self,
        here_id: str,
        here_port: str,
        other_id: str,
        other_port: str,
        exclude_idx: int | None = None,
    ) -> tuple[int, int]:
        """Return prospective ``(slot_index, slot_count)`` on ``(here_id, here_port)`` for candidate ``(other_id, other_port)``."""
        hx, hy = float(self.nodes[here_id]["x"]), float(self.nodes[here_id]["y"])

        def _slot_key(oid: str, oport: str) -> float:
            """Compute transverse topological sort key for ``(oid, oport)`` relative to ``(here_id, here_port)``."""
            ox, oy = float(self.nodes[oid]["x"]), float(self.nodes[oid]["y"])
            delta = (oy - hy) if here_port in ("E", "W") else (ox - hx)
            if here_port == oport and abs(delta) > 1e-3:
                return 1.0 / delta
            return delta

        entries: list[tuple[float, int]] = []
        for rec in self._elbow_records:
            r_idx = int(rec.get("idx", -1))
            if exclude_idx is not None and r_idx == exclude_idx:
                continue
            if not rec.get("auto_ports", False):
                continue
            u, v = rec["node1"], rec["node2"]
            fp_r, tp_r = rec["from_port"], rec["to_port"]
            if u == here_id and fp_r == here_port:
                entries.append((_slot_key(v, tp_r), r_idx))
            if v == here_id and tp_r == here_port:
                entries.append((_slot_key(u, fp_r), r_idx))

        cand_idx = exclude_idx if exclude_idx is not None else len(self._elbow_records)
        entries.append((_slot_key(other_id, other_port), cand_idx))
        entries.sort(key=lambda t: (t[0], t[1]))
        cnt = len(entries)
        for s_idx, (_, e_idx) in enumerate(entries):
            if e_idx == cand_idx:
                return (s_idx, cnt)
        return (0, cnt)

    def _faceOverflow(self, node_id: str, port: str, count: int) -> int:
        """Return how many of ``count`` endpoints exceed the face's capacity at 10.5 px spacing (0 if they fit)."""
        if count <= 1:
            return 0
        node = self.nodes[node_id]
        center = float(node["y"] if port in ("E", "W") else node["x"])
        lo, hi = self._portWallRange(node_id, port, count, center)
        capacity = 1 + int((hi - lo) / 10.5 + 1e-9)
        return max(0, count - capacity)

    def _chooseElbowPorts(
        self,
        node1: str,
        node2: str,
        from_port: Port | None,
        to_port: Port | None,
        stub: Number,
        exclude_idx: int | None = None,
        *,
        label: Any | None = None,
        text_size: Number | None = None,
    ) -> tuple[str, str]:
        """Select clean exit/entry ports, switching around intervening nodes or occupied forward corridors."""
        auto1, auto2 = self._autoPorts(node1, node2)
        f0 = (from_port or auto1).upper()
        t0 = (to_port or auto2).upper()
        if from_port is not None and to_port is not None:
            return (f0, t0)

        dx = float(self.nodes[node2]['x']) - float(self.nodes[node1]['x'])
        dy = float(self.nodes[node2]['y']) - float(self.nodes[node1]['y'])
        clearance = max(8.0, 0.45 * float(stub))
        prior = self._priorElbowSegments(exclude_idx)
        fs0 = self._prospectiveSlot(node1, f0, node2, t0, exclude_idx)
        ts0 = self._prospectiveSlot(node2, t0, node1, f0, exclude_idx)
        p1_0 = self._portPointWithSlot(node1, f0, *fs0)
        p2_0 = self._portPointWithSlot(node2, t0, *ts0)
        pts0 = (
            _flow_vpsc.straight_chord(self, node1, f0, fs0, node2, t0, ts0, stub, prior)
            or self._routeOrthogonal(p1_0, self._PORT_DIRS[f0], p2_0, self._PORT_DIRS[t0], stub)
        )

        # Backward horizontal feedback edge in the same row: avoid squeezing into a narrow inter-node gap
        # when a forward edge already uses that gap or when the backward label is wider than the gap.
        same_row_backward_tight = False
        if (
            from_port is None
            and to_port is None
            and dx < -1e-3
            and abs(dy) <= 0.65 * (float(self.nodes[node1]['h']) + float(self.nodes[node2]['h']))
        ):
            raw_p1_x = float(self.getPort(node1, f0)[0])  # type: ignore[arg-type]
            raw_p2_x = float(self.getPort(node2, t0)[0])  # type: ignore[arg-type]
            clear_gap = raw_p1_x - raw_p2_x
            if clear_gap < 2.2 * float(stub):
                same_row_backward_tight = True
            elif label is not None:
                etsz = self._defaultEdgeTextSize() if text_size is None else float(text_size)
                lw, _ = self._measureEdgeLabelSpan(label, etsz, None, False)
                if lw > clear_gap - 6.0:
                    same_row_backward_tight = True

        # Keep standard facing ports whenever the direct route is free of other nodes, trunks, and crossings!
        overflow0 = self._faceOverflow(node1, f0, fs0[1]) + self._faceOverflow(node2, t0, ts0[1])
        if (
            not same_row_backward_tight
            and overflow0 == 0
            and not self._routeHitsObstacles(pts0, node1, node2, clearance, prior)
            and self._countRouteCrossings(pts0, prior) == 0
        ):
            return (f0, t0)

        if from_port is not None:
            cands = [(f0, tp) for tp in ('W', 'E', 'N', 'S') if (f0, tp) != (f0, t0)]
            cands.insert(0, (f0, t0))
        elif to_port is not None:
            cands = [(fp, t0) for fp in ('E', 'W', 'S', 'N') if (fp, t0) != (f0, t0)]
            cands.insert(0, (f0, t0))
        elif abs(dx) > 18.0 and abs(dy) > 18.0:
            v_out, v_in = ('S', 'N') if dy > 0 else ('N', 'S')
            h_out, h_in = ('E', 'W') if dx > 0 else ('W', 'E')
            if abs(dy) >= abs(dx):
                cands = [(v_out, v_in), (v_out, h_in), (h_out, v_in), (h_out, h_in)]
            else:
                cands = [(v_out, v_in), (v_out, h_in), (h_out, h_in), (h_out, v_in)]
            cands.extend([(v_out, v_out), (v_in, v_in), (h_out, h_out), (h_in, h_in), (v_in, h_out), (h_in, v_out)])
        elif abs(dx) >= abs(dy):
            if dx < 0:
                cands = [('S', 'S'), ('N', 'N'), (f0, t0), ('S', 'E'), ('N', 'E')]
            else:
                cands = [('N', 'N'), ('S', 'S'), (f0, t0), ('N', 'W'), ('S', 'W')]
        else:
            v_in = 'N' if dy > 0 else 'S'
            cands = [('E', 'E'), ('W', 'W'), (f0, t0), ('E', v_in), ('W', v_in)]

        seen_cands: set[tuple[str, str]] = set()
        dedup_cands: list[tuple[str, str]] = []
        for pair in cands:
            if pair not in seen_cands:
                seen_cands.add(pair)
                dedup_cands.append(pair)

        best_pair = dedup_cands[0]
        best_cost = float("inf")
        for idx_c, (fp, tp) in enumerate(dedup_cands):
            fs_c = self._prospectiveSlot(node1, fp, node2, tp, exclude_idx)
            ts_c = self._prospectiveSlot(node2, tp, node1, fp, exclude_idx)
            pa = self._portPointWithSlot(node1, fp, *fs_c)
            pb = self._portPointWithSlot(node2, tp, *ts_c)
            min_len = abs(float(pb[0]) - float(pa[0])) + abs(float(pb[1]) - float(pa[1]))
            tight_pen = 650.0 if (same_row_backward_tight and (fp, tp) == (f0, t0)) else 0.0
            tight_pen += 420.0 * (self._faceOverflow(node1, fp, fs_c[1]) + self._faceOverflow(node2, tp, ts_c[1]))
            base_lb = tight_pen + 0.35 * min_len + 22.0 * idx_c
            if base_lb >= best_cost:
                continue
            prior_trunks, shared_faces = self._priorSegmentsForPortPair(node1, fp, node2, tp, exclude_idx)
            if base_lb + 55.0 * shared_faces >= best_cost:
                continue
            pts = (
                _flow_vpsc.straight_chord(self, node1, fp, fs_c, node2, tp, ts_c, stub, prior_trunks)
                or self._routeWithObstacles(node1, pa, fp, node2, pb, tp, stub, prior_trunks)
            )
            hits_node = self._routeHitsObstacles(pts, node1, node2, clearance * 0.7, ())
            hits_prior = self._routeHitsObstacles(pts, node1, node2, clearance * 0.4, prior_trunks)
            crossings = self._countRouteCrossings(pts, prior_trunks)
            plen = sum(math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in zip(pts[:-1], pts[1:]))
            bends = max(0, len(pts) - 2)
            cost = (
                (1e6 if hits_node else 0.0)
                + (800.0 if hits_prior else 0.0)
                + 180.0 * crossings
                + 55.0 * shared_faces
                + tight_pen
                + 45.0 * bends
                + 0.35 * plen
                + 22.0 * idx_c
            )
            if cost < best_cost:
                best_cost = cost
                best_pair = (fp, tp)
        return best_pair

    def _routeWithObstacles(
        self,
        node1: str,
        p1: Point,
        from_port: str,
        node2: str,
        p2: Point,
        to_port: str,
        stub: Number,
        prior_segs: Sequence[tuple[Point, Point]] = (),
    ) -> list[Point]:
        """Route an orthogonal polyline from ``p1`` to ``p2``, detouring around intervening nodes."""
        d1, d2 = self._PORT_DIRS[from_port], self._PORT_DIRS[to_port]
        st = max(8.0, float(stub))
        base_pts = self._routeOrthogonal(p1, d1, p2, d2, st)
        clearance = max(8.0, 0.45 * st)
        if (
            not self._routeHitsObstacles(base_pts, node1, node2, clearance, prior_segs)
            and self._countRouteCrossings(base_pts, prior_segs) == 0
        ):
            return base_pts

        def _clear_stub_pt(
            nid_s: str, pt_s: Point, port_s: str, d_s: tuple[int, int], stub_len: float, margin_len: float
        ) -> Point:
            """Extend stub by ``stub_len`` and at least ``margin_len`` past the node's outer AABB."""
            nb0, nb1, nb2, nb3 = self._nodeBBox(nid_s, pad=0.0)
            sx, sy = float(pt_s[0]) + stub_len * d_s[0], float(pt_s[1]) + stub_len * d_s[1]
            if port_s == 'W':
                sx = min(sx, nb0 - margin_len)
            elif port_s == 'E':
                sx = max(sx, nb2 + margin_len)
            elif port_s == 'N':
                sy = min(sy, nb1 - margin_len)
            elif port_s == 'S':
                sy = max(sy, nb3 + margin_len)
            return (sx, sy)

        out_margin = max(6.0, 0.45 * st)
        min_st = min(st, max(9.0, out_margin))
        s1 = _clear_stub_pt(node1, p1, from_port, d1, st, out_margin)
        s2 = _clear_stub_pt(node2, p2, to_port, d2, st, out_margin)
        s1_min = _clear_stub_pt(node1, p1, from_port, d1, min_st, min(out_margin, min_st))
        s2_min = _clear_stub_pt(node2, p2, to_port, d2, min_st, min(out_margin, min_st))
        chan_step = max(18.0, 1.35 * self._defaultEdgeTextSize())

        any_group_avoid = any(g.get("avoid_non_members", False) for g in self._groups)
        search_tries: tuple[tuple[float, bool], ...] = (
            ((max(clearance, st), True), (4.0, True), (4.0, False))
            if any_group_avoid
            else ((max(clearance, st), False), (4.0, False))
        )

        for pad_try, avoid_grp_bodies in search_tries:
            xs_raw: list[float] = [s1[0], s2[0], s1_min[0], s2_min[0], 0.5 * (s1[0] + s2[0])]
            ys_raw: list[float] = [s1[1], s2[1], s1_min[1], s2_min[1], 0.5 * (s1[1] + s2[1])]
            obs_boxes: list[tuple[str, tuple[float, float, float, float]]] = []
            end_clear = min(max(2.5, out_margin - 1.5), pad_try * 0.78)
            for nid in self.nodes:
                if nid in (node1, node2):
                    obs_boxes.append((nid, self._nodeBBox(nid, pad=end_clear)))
                else:
                    obs_boxes.append((nid, self._nodeBBox(nid, pad=pad_try * 0.78)))
                gx0, gy0, gx1, gy1 = self._nodeBBox(nid, pad=max(pad_try, st))
                xs_raw.extend((gx0, gx1))
                ys_raw.extend((gy0, gy1))
            if self._groups:
                extra_gboxes = self._extraRouteObstacleBoxes(
                    node1,
                    node2,
                    pad=pad_try * 0.65,
                    include_group_bodies=avoid_grp_bodies,
                    probe_pts=(p1, p2, s1, s2),
                )
                g_margin = max(10.0, 0.75 * st)
                for g_idx, gbx in enumerate(extra_gboxes):
                    obs_boxes.append((f"__grp_{g_idx}", gbx))
                    xs_raw.extend((gbx[0] - g_margin, gbx[2] + g_margin))
                    ys_raw.extend((gbx[1] - g_margin, gbx[3] + g_margin))
            for (qa, qb) in prior_segs:
                if abs(qa[1] - qb[1]) < 1e-5:
                    ys_raw.extend((float(qa[1]) - chan_step, float(qa[1]) + chan_step))
                if abs(qa[0] - qb[0]) < 1e-5:
                    xs_raw.extend((float(qa[0]) - chan_step, float(qa[0]) + chan_step))

            def _dedup_coords(vals: list[float], pinned: Sequence[float] = ()) -> list[float]:
                """Sort Hanan grid coordinates, insert wide-gap midpoints, and merge near-duplicates while keeping ``pinned`` exact."""
                sv = sorted(vals)
                mids = [0.5 * (a + b) for a, b in zip(sv[:-1], sv[1:]) if b - a > 12.0]
                pin_list = sorted(set(float(p) for p in pinned))
                merged = sorted(
                    [v for v in (sv + mids) if all(abs(v - p) > 0.5 for p in pin_list)] + pin_list
                )
                out_c: list[float] = []
                for v in merged:
                    if not out_c or abs(v - out_c[-1]) > 0.5 or v in pin_list:
                        out_c.append(v)
                return out_c

            pin_x = ([float(p1[0])] if from_port in ("N", "S") else []) + ([float(p2[0])] if to_port in ("N", "S") else [])
            pin_y = ([float(p1[1])] if from_port in ("E", "W") else []) + ([float(p2[1])] if to_port in ("E", "W") else [])
            xs = _dedup_coords(xs_raw, pin_x)
            ys = _dedup_coords(ys_raw, pin_y)
            ix_start = min(range(len(xs)), key=lambda i: abs(xs[i] - s1[0]))
            iy_start = min(range(len(ys)), key=lambda i: abs(ys[i] - s1[1]))
            ix_goal = min(range(len(xs)), key=lambda i: abs(xs[i] - s2[0]))
            iy_goal = min(range(len(ys)), key=lambda i: abs(ys[i] - s2[1]))
            ix_smin = min(range(len(xs)), key=lambda i: abs(xs[i] - s1_min[0]))
            iy_smin = min(range(len(ys)), key=lambda i: abs(ys[i] - s1_min[1]))
            ix_gmin = min(range(len(xs)), key=lambda i: abs(xs[i] - s2_min[0]))
            iy_gmin = min(range(len(ys)), key=lambda i: abs(ys[i] - s2_min[1]))
            start_min_grid = (xs[ix_smin], ys[iy_smin])
            goal_min_grid = (xs[ix_gmin], ys[iy_gmin])

            def _stub_guard_box(
                port_pt: Point,
                grid_pt: Point,
                d_vec: tuple[int, int],
            ) -> tuple[float, float, float, float] | None:
                """Build a thin forbidden box covering ``port_pt -> grid_pt`` (trimmed 1px off ``grid_pt``)."""
                trim = 1.0
                pad_t = 3.0
                if d_vec[0] != 0:
                    xa = float(port_pt[0])
                    xb = float(grid_pt[0]) - d_vec[0] * trim
                    if (xb - xa) * d_vec[0] <= 0.5:
                        return None
                    ym = 0.5 * (float(port_pt[1]) + float(grid_pt[1]))
                    return (min(xa, xb), ym - pad_t, max(xa, xb), ym + pad_t)
                ya = float(port_pt[1])
                yb = float(grid_pt[1]) - d_vec[1] * trim
                if (yb - ya) * d_vec[1] <= 0.5:
                    return None
                xm = 0.5 * (float(port_pt[0]) + float(grid_pt[0]))
                return (xm - pad_t, min(ya, yb), xm + pad_t, max(ya, yb))

            stub1_guard = _stub_guard_box(p1, start_min_grid, d1)
            stub2_guard = _stub_guard_box(p2, goal_min_grid, d2)

            def _seg_blocked(a: Point, b: Point, *, skip_nid: str | None = None, check_stubs: bool = False) -> bool:
                """Return True if orthogonal segment ``a -> b`` intersects any padded obstacle or stub guard."""
                if any(self._segHitsBox(a, b, box) for nid, box in obs_boxes if nid != skip_nid):
                    return True
                if check_stubs:
                    if stub1_guard is not None and self._segHitsBox(a, b, stub1_guard):
                        return True
                    if stub2_guard is not None and self._segHitsBox(a, b, stub2_guard):
                        return True
                return False

            def _stub_candidates(
                ix_a: int, iy_a: int, ix_b: int, iy_b: int, port_pt: Point, skip_id: str
            ) -> list[tuple[int, int, float]]:
                """Collect unblocked grid points ``(ix, iy, stub_cost)`` between ``s_min`` and nominal ``s``."""
                if ix_a == ix_b:
                    pairs = [(ix_a, j) for j in range(min(iy_a, iy_b), max(iy_a, iy_b) + 1)]
                else:
                    pairs = [(i, iy_a) for i in range(min(ix_a, ix_b), max(ix_a, ix_b) + 1)]
                nom_pt = (xs[ix_b], ys[iy_b])
                nom_d = max(1e-6, math.hypot(nom_pt[0] - float(port_pt[0]), nom_pt[1] - float(port_pt[1])))
                min_pt = (xs[ix_a], ys[iy_a])
                min_d = math.hypot(min_pt[0] - float(port_pt[0]), min_pt[1] - float(port_pt[1]))
                span_d = max(1e-6, nom_d - min_d)
                out_pts: list[tuple[int, int, float]] = []
                for cx, cy in pairs:
                    gpt = (xs[cx], ys[cy])
                    if _seg_blocked(port_pt, gpt, skip_nid=skip_id):
                        continue
                    cur_d = math.hypot(gpt[0] - float(port_pt[0]), gpt[1] - float(port_pt[1]))
                    short_frac = max(0.0, min(1.0, (nom_d - cur_d) / span_d)) if nom_d > min_d + 0.5 else 0.0
                    # Count any prior perpendicular trunks crossed (or touched at gpt) by the port<->gpt stub!
                    ext_pt = (
                        float(gpt[0]) + (2.0 if float(gpt[0]) < float(port_pt[0]) - 1e-5 else (-2.0 if float(gpt[0]) > float(port_pt[0]) + 1e-5 else 0.0)),
                        float(gpt[1]) + (2.0 if float(gpt[1]) < float(port_pt[1]) - 1e-5 else (-2.0 if float(gpt[1]) > float(port_pt[1]) + 1e-5 else 0.0)),
                    )
                    # ext_pt nudges 2px outward from port_pt past gpt so a trunk sitting right on gpt is counted
                    out_ext = (2.0 * float(gpt[0]) - ext_pt[0], 2.0 * float(gpt[1]) - ext_pt[1])
                    stub_cr = self._countRouteCrossings([port_pt, out_ext], prior_segs)
                    out_pts.append((cx, cy, cur_d + 28.0 * short_frac + 140.0 * stub_cr))
                return out_pts

            start_cands = _stub_candidates(ix_smin, iy_smin, ix_start, iy_start, p1, node1)
            goal_cands = _stub_candidates(ix_gmin, iy_gmin, ix_goal, iy_goal, p2, node2)
            if not start_cands or not goal_cands:
                continue

            init_dir = 0 if d1[0] != 0 else 1  # 0 = horizontal, 1 = vertical
            goal_dir = 0 if d2[0] != 0 else 1
            soft_tol = max(10.0, 0.7 * chan_step)
            hard_tol = 4.8
            nx = len(xs)
            ny = len(ys)

            # Precompute elementary Hanan-grid edge costs (-1.0 = blocked, >= 0 = step_len + ov_pen)
            # in O(|obstacles| + |prior_segs|) via binary search instead of O(|V| * |obstacles|) inner-loop tests.
            dx_steps = [xs[i + 1] - xs[i] for i in range(nx - 1)]
            dy_steps = [ys[j + 1] - ys[j] for j in range(ny - 1)]
            h_cost = [list(dx_steps) for _ in range(ny)]
            v_cost = [list(dy_steps) for _ in range(nx)]

            all_obs = [box for _, box in obs_boxes]
            if stub1_guard is not None:
                all_obs.append(stub1_guard)
            if stub2_guard is not None:
                all_obs.append(stub2_guard)

            for rx0, ry0, rx1, ry1 in all_obs:
                bx0, by0, bx1, by1 = rx0 + 1e-5, ry0 + 1e-5, rx1 - 1e-5, ry1 - 1e-5
                if bx0 >= bx1 or by0 >= by1:
                    continue
                if nx > 1:
                    jh_lo = bisect_right(ys, by0)
                    jh_hi = bisect_left(ys, by1)
                    if jh_lo < jh_hi:
                        ih_lo = max(0, bisect_right(xs, bx0) - 1)
                        ih_hi = min(nx - 1, bisect_left(xs, bx1))
                        if ih_lo < ih_hi:
                            for j_idx in range(jh_lo, jh_hi):
                                row_h = h_cost[j_idx]
                                for i_idx in range(ih_lo, ih_hi):
                                    row_h[i_idx] = -1.0
                if ny > 1:
                    iv_lo = bisect_right(xs, bx0)
                    iv_hi = bisect_left(xs, bx1)
                    if iv_lo < iv_hi:
                        jv_lo = max(0, bisect_right(ys, by0) - 1)
                        jv_hi = min(ny - 1, bisect_left(ys, by1))
                        if jv_lo < jv_hi:
                            for i_idx in range(iv_lo, iv_hi):
                                col_v = v_cost[i_idx]
                                for j_idx in range(jv_lo, jv_hi):
                                    col_v[j_idx] = -1.0

            for qa, qb in prior_segs:
                qax, qay = float(qa[0]), float(qa[1])
                qbx, qby = float(qb[0]), float(qb[1])
                if abs(qay - qby) < 1e-5:
                    if nx <= 1:
                        continue
                    qy = 0.5 * (qay + qby)
                    qx0, qx1 = (qax, qbx) if qax <= qbx else (qbx, qax)
                    if qx1 - qx0 <= 1.0:
                        continue
                    jh_lo = bisect_right(ys, qy - soft_tol)
                    jh_hi = bisect_left(ys, qy + soft_tol)
                    ih_lo = max(0, bisect_right(xs, qx0 + 1.0) - 1)
                    ih_hi = min(nx - 1, bisect_left(xs, qx1 - 1.0))
                    if jh_lo < jh_hi and ih_lo < ih_hi:
                        for j_idx in range(jh_lo, jh_hi):
                            sep = abs(ys[j_idx] - qy)
                            if sep >= soft_tol:
                                continue
                            is_hard = sep < hard_tol
                            row_h = h_cost[j_idx]
                            for i_idx in range(ih_lo, ih_hi):
                                if row_h[i_idx] < 0.0:
                                    continue
                                x_a = xs[i_idx]
                                x_b = xs[i_idx + 1]
                                ov = (x_b if x_b < qx1 else qx1) - (x_a if x_a > qx0 else qx0)
                                if ov > 1.0:
                                    row_h[i_idx] += (4500.0 + 4.0 * ov) if is_hard else (28.0 + 0.35 * ov)
                    # Penalize perpendicular vertical steps crossing this horizontal prior segment
                    if ny > 1:
                        ic_lo = bisect_right(xs, qx0 + 1.5)
                        ic_hi = bisect_left(xs, qx1 - 1.5)
                        j_cr = bisect_right(ys, qy + 1e-4) - 1
                        if ic_lo < ic_hi and 0 <= j_cr < ny - 1 and ys[j_cr] <= qy + 1e-4 < ys[j_cr + 1]:
                            for i_idx in range(ic_lo, ic_hi):
                                if v_cost[i_idx][j_cr] >= 0.0:
                                    v_cost[i_idx][j_cr] += 140.0
                elif abs(qax - qbx) < 1e-5:
                    if ny <= 1:
                        continue
                    qx = 0.5 * (qax + qbx)
                    qy0, qy1 = (qay, qby) if qay <= qby else (qby, qay)
                    if qy1 - qy0 <= 1.0:
                        continue
                    iv_lo = bisect_right(xs, qx - soft_tol)
                    iv_hi = bisect_left(xs, qx + soft_tol)
                    jv_lo = max(0, bisect_right(ys, qy0 + 1.0) - 1)
                    jv_hi = min(ny - 1, bisect_left(ys, qy1 - 1.0))
                    if iv_lo < iv_hi and jv_lo < jv_hi:
                        for i_idx in range(iv_lo, iv_hi):
                            sep = abs(xs[i_idx] - qx)
                            if sep >= soft_tol:
                                continue
                            is_hard = sep < hard_tol
                            col_v = v_cost[i_idx]
                            for j_idx in range(jv_lo, jv_hi):
                                if col_v[j_idx] < 0.0:
                                    continue
                                y_a = ys[j_idx]
                                y_b = ys[j_idx + 1]
                                ov = (y_b if y_b < qy1 else qy1) - (y_a if y_a > qy0 else qy0)
                                if ov > 1.0:
                                    col_v[j_idx] += (4500.0 + 4.0 * ov) if is_hard else (28.0 + 0.35 * ov)
                    # Penalize perpendicular horizontal steps crossing this vertical prior segment
                    if nx > 1:
                        jc_lo = bisect_right(ys, qy0 + 1.5)
                        jc_hi = bisect_left(ys, qy1 - 1.5)
                        i_cr = bisect_right(xs, qx + 1e-4) - 1
                        if jc_lo < jc_hi and 0 <= i_cr < nx - 1 and xs[i_cr] <= qx + 1e-4 < xs[i_cr + 1]:
                            for j_idx in range(jc_lo, jc_hi):
                                if h_cost[j_idx][i_cr] >= 0.0:
                                    h_cost[j_idx][i_cr] += 140.0

            # Flat-state Dijkstra over state = (ix * ny + iy) * 2 + dir (0 = horiz, 1 = vert),
            # plus one virtual super-goal state = n_states selecting the lowest-cost arrival stub.
            ny2 = ny * 2
            n_states = nx * ny2
            super_goal = n_states
            inf_v = float("inf")
            dist_arr = [inf_v] * (n_states + 1)
            parent_arr = [-1] * (n_states + 1)
            pq_f: list[tuple[float, int]] = []
            start_cells: set[tuple[int, int]] = set()
            for sx_c, sy_c, scost in start_cands:
                st_id = sx_c * ny2 + sy_c * 2 + init_dir
                dist_arr[st_id] = scost
                pq_f.append((scost, st_id))
                start_cells.add((sx_c, sy_c))
            goal_map: dict[tuple[int, int], float] = {(gx_c, gy_c): gcost for gx_c, gy_c, gcost in goal_cands}
            for sx_c, sy_c, scost in start_cands:
                g_pen0 = goal_map.get((sx_c, sy_c))
                if g_pen0 is not None and (init_dir != goal_dir or (d1[0] == -d2[0] and d1[1] == -d2[1])):
                    st_id0 = sx_c * ny2 + sy_c * 2 + init_dir
                    gtot0 = scost + (60.0 if init_dir != goal_dir else 0.0) + g_pen0
                    if gtot0 + 1e-6 < dist_arr[super_goal]:
                        dist_arr[super_goal] = gtot0
                        parent_arr[super_goal] = st_id0
                        pq_f.append((gtot0, super_goal))
            heapq.heapify(pq_f)
            goal_state_id = -1
            d1x, d1y = d1[0], d1[1]
            d2x, d2y = d2[0], d2[1]
            heappop = heapq.heappop
            heappush = heapq.heappush

            while pq_f:
                cost, state = heappop(pq_f)
                if cost > dist_arr[state] + 1e-6:
                    continue
                if state == super_goal:
                    goal_state_id = parent_arr[super_goal]
                    break
                c_dir = state & 1
                rem = state >> 1
                cx_i = rem // ny
                cy_i = rem - cx_i * ny
                is_start = (cx_i, cy_i) in start_cells
                row_hc = h_cost[cy_i]
                col_vc = v_cost[cx_i]

                # 1) Step West: (cx_i - 1, cy_i, dir=0)
                if cx_i > 0:
                    ec = row_hc[cx_i - 1]
                    if ec >= 0.0 and not (is_start and d1x > 0):
                        nx_i = cx_i - 1
                        ncost = cost + ec + (60.0 if c_dir != 0 else 0.0)
                        nstate = state - ny2 - c_dir
                        if ncost + 1e-6 < dist_arr[nstate]:
                            dist_arr[nstate] = ncost
                            parent_arr[nstate] = state
                            heappush(pq_f, (ncost, nstate))
                        g_pen = goal_map.get((nx_i, cy_i))
                        if g_pen is not None and not (d2x < 0):
                            gtot = ncost + (60.0 if goal_dir != 0 else 0.0) + g_pen
                            if gtot + 1e-6 < dist_arr[super_goal]:
                                dist_arr[super_goal] = gtot
                                parent_arr[super_goal] = nstate
                                heappush(pq_f, (gtot, super_goal))

                # 2) Step East: (cx_i + 1, cy_i, dir=0)
                if cx_i + 1 < nx:
                    ec = row_hc[cx_i]
                    if ec >= 0.0 and not (is_start and d1x < 0):
                        nx_i = cx_i + 1
                        ncost = cost + ec + (60.0 if c_dir != 0 else 0.0)
                        nstate = state + ny2 - c_dir
                        if ncost + 1e-6 < dist_arr[nstate]:
                            dist_arr[nstate] = ncost
                            parent_arr[nstate] = state
                            heappush(pq_f, (ncost, nstate))
                        g_pen = goal_map.get((nx_i, cy_i))
                        if g_pen is not None and not (d2x > 0):
                            gtot = ncost + (60.0 if goal_dir != 0 else 0.0) + g_pen
                            if gtot + 1e-6 < dist_arr[super_goal]:
                                dist_arr[super_goal] = gtot
                                parent_arr[super_goal] = nstate
                                heappush(pq_f, (gtot, super_goal))

                # 3) Step North: (cx_i, cy_i - 1, dir=1)
                if cy_i > 0:
                    ec = col_vc[cy_i - 1]
                    if ec >= 0.0 and not (is_start and d1y > 0):
                        ny_i = cy_i - 1
                        ncost = cost + ec + (60.0 if c_dir != 1 else 0.0)
                        nstate = state - 2 + (1 - c_dir)
                        if ncost + 1e-6 < dist_arr[nstate]:
                            dist_arr[nstate] = ncost
                            parent_arr[nstate] = state
                            heappush(pq_f, (ncost, nstate))
                        g_pen = goal_map.get((cx_i, ny_i))
                        if g_pen is not None and not (d2y < 0):
                            gtot = ncost + (60.0 if goal_dir != 1 else 0.0) + g_pen
                            if gtot + 1e-6 < dist_arr[super_goal]:
                                dist_arr[super_goal] = gtot
                                parent_arr[super_goal] = nstate
                                heappush(pq_f, (gtot, super_goal))

                # 4) Step South: (cx_i, cy_i + 1, dir=1)
                if cy_i + 1 < ny:
                    ec = col_vc[cy_i]
                    if ec >= 0.0 and not (is_start and d1y < 0):
                        ny_i = cy_i + 1
                        ncost = cost + ec + (60.0 if c_dir != 1 else 0.0)
                        nstate = state + 2 + (1 - c_dir)
                        if ncost + 1e-6 < dist_arr[nstate]:
                            dist_arr[nstate] = ncost
                            parent_arr[nstate] = state
                            heappush(pq_f, (ncost, nstate))
                        g_pen = goal_map.get((cx_i, ny_i))
                        if g_pen is not None and not (d2y > 0):
                            gtot = ncost + (60.0 if goal_dir != 1 else 0.0) + g_pen
                            if gtot + 1e-6 < dist_arr[super_goal]:
                                dist_arr[super_goal] = gtot
                                parent_arr[super_goal] = nstate
                                heappush(pq_f, (gtot, super_goal))

            if goal_state_id >= 0:
                chain: list[Point] = []
                cur_sid = goal_state_id
                while cur_sid >= 0:
                    rem_s = cur_sid >> 1
                    sx_i = rem_s // ny
                    sy_i = rem_s - sx_i * ny
                    chain.append((xs[sx_i], ys[sy_i]))
                    cur_sid = parent_arr[cur_sid]
                chain.reverse()
                return self._erasePolylineLoops(self._simplifyPath([p1, *chain, p2]))

        return base_pts

    @staticmethod
    def _routeOrthogonal(p1: Point, d1: tuple[int, int], p2: Point, d2: tuple[int, int], stub: Number) -> list[Point]:
        """Orthogonal route from port ``p1`` (facing ``d1``) to port ``p2`` (facing ``d2``)."""
        transposed = d1[0] == 0
        if transposed:
            p1, p2 = (p1[1], p1[0]), (p2[1], p2[0])
            d1, d2 = (d1[1], d1[0]), (d2[1], d2[0])
        (x1, y1), (x2, y2) = p1, p2
        s1 = (x1 + stub * d1[0], y1)
        s2 = (x2 + stub * d2[0], y2 + stub * d2[1])

        if d2[1] == 0:
            if d1[0] == -d2[0]:
                fwd_gap = (x2 - x1) * d1[0]
                if fwd_gap >= max(10.0, min(2.0 * float(stub), 16.0)):
                    mx = (x1 + x2) / 2
                    pts = [p1, (mx, y1), (mx, y2), p2]
                else:
                    my = (y1 + y2) / 2
                    pts = [p1, s1, (s1[0], my), (s2[0], my), s2, p2]
            else:
                X = max(s1[0], s2[0]) if d1[0] > 0 else min(s1[0], s2[0])
                pts = [p1, (X, y1), (X, y2), p2]
        else:
            corner = (x2, y1)
            ahead_of_1 = (x2 - x1) * d1[0] >= stub
            ahead_of_2 = (y1 - y2) * d2[1] >= stub
            if ahead_of_1 and ahead_of_2:
                pts = [p1, corner, p2]
            elif ahead_of_1:
                mx = (x1 + x2) / 2 if (x2 - x1) * d1[0] > 0 else s1[0]
                pts = [p1, (mx, y1), (mx, s2[1]), s2, p2]
            else:
                pts = [p1, s1, (s1[0], s2[1]), s2, p2]

        if transposed:
            pts = [(b, a) for (a, b) in pts]
        return Flow._simplifyPath(pts)

    @staticmethod
    def _simplifyPath(points: Sequence[Point], eps: float = 1e-6) -> list[Point]:
        """Remove near-duplicate and straight-through collinear route points."""
        out: list[Point] = []
        for p in points:
            p = (float(p[0]), float(p[1]))
            if out and abs(out[-1][0] - p[0]) < eps and abs(out[-1][1] - p[1]) < eps:
                continue
            if len(out) >= 2:
                (ax, ay), (bx, by) = out[-2], out[-1]
                if abs((bx - ax) * (p[1] - ay) - (by - ay) * (p[0] - ax)) < eps:
                    out[-1] = p
                    continue
            out.append(p)
        return out

    @classmethod
    def _erasePolylineLoops(cls, points: Sequence[Point]) -> list[Point]:
        """Splice out any self-intersecting sub-loops in an orthogonal polyline while preserving port tangents."""
        pts = cls._simplifyPath(points)
        for _ in range(16):
            m = len(pts)
            if m < 4:
                break
            spliced = False
            for i in range(m - 3):
                ax0, ay0 = float(pts[i][0]), float(pts[i][1])
                ax1, ay1 = float(pts[i + 1][0]), float(pts[i + 1][1])
                a_horiz = abs(ay0 - ay1) < 1e-5
                a_vert = abs(ax0 - ax1) < 1e-5
                if not (a_horiz or a_vert):
                    continue
                for j in range(m - 2, i + 1, -1):
                    bx0, by0 = float(pts[j][0]), float(pts[j][1])
                    bx1, by1 = float(pts[j + 1][0]), float(pts[j + 1][1])
                    b_horiz = abs(by0 - by1) < 1e-5
                    b_vert = abs(bx0 - bx1) < 1e-5
                    hit: Point | None = None
                    if a_horiz and b_vert:
                        if (
                            min(ax0, ax1) - 1e-5 <= bx0 <= max(ax0, ax1) + 1e-5
                            and min(by0, by1) - 1e-5 <= ay0 <= max(by0, by1) + 1e-5
                        ):
                            hit = (bx0, ay0)
                    elif a_vert and b_horiz:
                        if (
                            min(bx0, bx1) - 1e-5 <= ax0 <= max(bx0, bx1) + 1e-5
                            and min(ay0, ay1) - 1e-5 <= by0 <= max(ay0, ay1) + 1e-5
                        ):
                            hit = (ax0, by0)
                    if hit is None:
                        continue
                    if i == 0 and math.hypot(hit[0] - ax0, hit[1] - ay0) < 2.5:
                        continue
                    if j == m - 2 and math.hypot(bx1 - hit[0], by1 - hit[1]) < 2.5:
                        continue
                    pts = cls._simplifyPath([*pts[: i + 1], hit, *pts[j + 1 :]])
                    spliced = True
                    break
                if spliced:
                    break
            if not spliced:
                break
        return pts

    @staticmethod
    def _roundedPathData(points: Sequence[Point], radius: Number) -> str:
        """Build path data with quadratic rounded corners bounded by segment lengths."""
        d = [f'M{points[0][0]:.2f} {points[0][1]:.2f}']
        for i in range(1, len(points) - 1):
            (ax, ay), (bx, by), (cx, cy) = points[i - 1], points[i], points[i + 1]
            l1 = np.hypot(bx - ax, by - ay)
            l2 = np.hypot(cx - bx, cy - by)
            r = min(radius, l1 / 2, l2 / 2)
            if r <= 0 or l1 == 0 or l2 == 0:
                d.append(f'L{bx:.2f} {by:.2f}')
                continue
            sx, sy = bx - (bx - ax) / l1 * r, by - (by - ay) / l1 * r
            ex, ey = bx + (cx - bx) / l2 * r, by + (cy - by) / l2 * r
            d.append(f'L{sx:.2f} {sy:.2f} Q{bx:.2f} {by:.2f} {ex:.2f} {ey:.2f}')
        d.append(f'L{points[-1][0]:.2f} {points[-1][1]:.2f}')
        return ' '.join(d)

    def _computePortSlots(self) -> dict[tuple[int, str], tuple[int, int]]:
        """Assign topologically ordered ``(slot_index, slot_count)`` per ``(edge_idx, 'from'|'to')``."""
        face_users: dict[tuple[str, str], list[tuple[float, int, str]]] = {}
        for rec in self._elbow_records:
            if not rec.get("auto_ports", False):
                continue
            idx = int(rec["idx"])
            u, v = rec["node1"], rec["node2"]
            fp, tp = rec["from_port"], rec["to_port"]
            ux, uy = float(self.nodes[u]['x']), float(self.nodes[u]['y'])
            vx, vy = float(self.nodes[v]['x']), float(self.nodes[v]['y'])
            for side, here_id, here_port, hx, hy, ox, oy, other_port in (
                ("from", u, fp, ux, uy, vx, vy, tp),
                ("to", v, tp, vx, vy, ux, uy, fp),
            ):
                delta = (oy - hy) if here_port in ('E', 'W') else (ox - hx)
                if here_port == other_port and abs(delta) > 1e-3:
                    # Nested U-turns: inner shorter loop sits toward the neighbor, outer loop wraps around!
                    sort_k = 1.0 / delta
                else:
                    sort_k = delta
                face_users.setdefault((here_id, here_port), []).append((sort_k, idx, side))

        slots: dict[tuple[int, str], tuple[int, int]] = {}
        for entries in face_users.values():
            entries.sort(key=lambda t: (t[0], t[1]))
            cnt = len(entries)
            for s_idx, (_, e_idx, side) in enumerate(entries):
                slots[(e_idx, side)] = (s_idx, cnt)
        return slots

    @staticmethod
    def _boxOverlapArea(a: tuple[float, float, float, float], b: tuple[float, float, float, float]) -> float:
        """Return intersection area of two ``(x0, y0, x1, y1)`` boxes."""
        ow = min(a[2], b[2]) - max(a[0], b[0])
        oh = min(a[3], b[3]) - max(a[1], b[1])
        return (ow * oh) if (ow > 0.0 and oh > 0.0) else 0.0

    def _groupBorderSegments(self) -> list[tuple[Point, Point]]:
        """Return outer border segments of all active subgraph/swimlane containers for label avoidance."""
        if not self._groups:
            return []
        segs: list[tuple[Point, Point]] = []
        for g in self._groups:
            gx0, gy0, gx1, gy1 = (float(v) for v in g["box"])
            segs.extend((
                ((gx0, gy0), (gx1, gy0)),
                ((gx1, gy0), (gx1, gy1)),
                ((gx0, gy1), (gx1, gy1)),
                ((gx0, gy0), (gx0, gy1)),
            ))
        return segs

    def _segmentWallSplitFracs(
        self,
        a: Point,
        b: Point,
        base_fracs: Sequence[float],
    ) -> list[float]:
        """Augment ``base_fracs`` with clear sub-interval midpoints when group walls cross ``a -> b``."""
        out = list(base_fracs)
        if not self._groups:
            return out
        ax, ay = float(a[0]), float(a[1])
        bx, by = float(b[0]), float(b[1])
        dx, dy = bx - ax, by - ay
        slen = math.hypot(dx, dy)
        if slen < 32.0:
            return out
        cuts: list[float] = []
        for (wx0, wy0), (wx1, wy1) in self._groupBorderSegments():
            ux, uy = float(wx1) - float(wx0), float(wy1) - float(wy0)
            denom = dx * uy - dy * ux
            if abs(denom) < 1e-6:
                continue
            rx, ry = float(wx0) - ax, float(wy0) - ay
            t_seg = (rx * uy - ry * ux) / denom
            u_wall = (rx * dy - ry * dx) / denom
            if 0.04 < t_seg < 0.96 and -0.02 <= u_wall <= 1.02:
                cuts.append(t_seg)
        if not cuts:
            return out
        cuts.sort()
        dedup_cuts = [0.0]
        for c_val in cuts:
            if c_val - dedup_cuts[-1] > 0.04:
                dedup_cuts.append(c_val)
        if 1.0 - dedup_cuts[-1] > 0.04:
            dedup_cuts.append(1.0)
        else:
            dedup_cuts[-1] = 1.0
        for t0, t1 in zip(dedup_cuts[:-1], dedup_cuts[1:]):
            if (t1 - t0) * slen < 18.0:
                continue
            tm = min(0.88, max(0.12, 0.5 * (t0 + t1)))
            if all(abs(tm - et) > 0.025 for et in out):
                out.append(tm)
        return out

    def _selectBestElbowLabel(
        self,
        points: Sequence[Point],
        label_segment: int | Literal['longest'],
        node1: str,
        node2: str,
        label: Any,
        text_size: Number,
        text_style: str | None,
        latex: bool,
        gap: float,
        all_edge_segs: Sequence[tuple[int, int, Point, Point]] = (),
        edge_idx: int = -1,
        prior_label_boxes: Sequence[tuple[float, float, float, float]] = (),
        milp_hint: tuple[int, int, float, int, bool] | None = None,
    ) -> tuple[Any, float, float, TextAnchor, str, str, tuple[float, float, float, float]]:
        """Choose ``(eff_label, lx, ly, anchor, baseline, latex_base, bbox)`` minimizing collisions with labels, nodes, group walls, and arrows."""
        segments = list(zip(points[:-1], points[1:]))
        seg_lens = [float(math.hypot(b[0] - a[0], b[1] - a[1])) for a, b in segments]
        max_len = max(seg_lens, default=0.0)
        if label_segment == 'longest':
            cand_indices = sorted(
                [i for i, sl in enumerate(seg_lens) if sl >= max(16.0, 0.28 * max_len)],
                key=lambda i: -seg_lens[i],
            )
            if not cand_indices:
                cand_indices = [max(range(len(segments)), key=lambda i: seg_lens[i])]
        else:
            cand_indices = [int(label_segment)]

        node_boxes = [self._nodeBBox(nid, 3.0) for nid in self.nodes]
        soft_node_boxes = [self._nodeBBox(nid, 10.5) for nid in self.nodes]
        group_borders = self._groupBorderSegments()
        port_boxes = [
            (float(pt_ep[0]) - 10.0, float(pt_ep[1]) - 10.0, float(pt_ep[0]) + 10.0, float(pt_ep[1]) + 10.0)
            for pt_ep in (points[0], points[-1])
        ]
        if self._groups:
            for g in self._groups:
                hb = g.get("header_box")
                if hb is not None:
                    node_boxes.append((hb[0] - 2.0, hb[1] - 2.0, hb[2] + 2.0, hb[3] + 2.0))
                    soft_node_boxes.append((hb[0] - 6.0, hb[1] - 6.0, hb[2] + 6.0, hb[3] + 6.0))
        best_choice: tuple[Any, float, float, TextAnchor, str, str, tuple[float, float, float, float]] | None = None
        best_score = float("inf")

        for s_idx in cand_indices:
            (ax, ay), (bx, by) = points[s_idx], points[s_idx + 1]
            slen = seg_lens[s_idx]
            is_horiz = abs(float(ay) - float(by)) < 1e-6
            prev_pt = points[s_idx - 1] if s_idx > 0 else (float(self.nodes[node1]['x']), float(self.nodes[node1]['y']))
            next_pt = points[s_idx + 2] if (s_idx + 2) < len(points) else (float(self.nodes[node2]['x']), float(self.nodes[node2]['y']))

            label_variants: list[tuple[Any, bool]] = [(label, False)]
            if label_segment == 'longest':
                base_t = [0.5, 0.30, 0.70, 0.18, 0.82] if slen >= 72.0 else ([0.5, 0.30, 0.70] if slen >= 40.0 else [0.5])
                t_list = self._segmentWallSplitFracs((ax, ay), (bx, by), base_t)
            else:
                t_list = [0.5]
            if is_horiz:
                comp = self._compactEdgeLabelForSpan(label, max(slen - 6.0, 28.0), text_size, text_style, latex)
                if comp != label:
                    label_variants.append((comp, True))
                # On long horizontal trunks running through tight inter-row corridors, discover open inter-column
                # gap pockets along [min(ax, bx), max(ax, bx)] and offer 2-line wrapping sized to those pockets.
                if label_segment == 'longest' and slen >= 72.0 and abs(float(bx) - float(ax)) > 1e-3:
                    seg_x0, seg_x1 = min(float(ax), float(bx)), max(float(ax), float(bx))
                    band_y = gap + 2.4 * float(text_size)
                    occ = sorted(
                        (max(seg_x0, nb[0]), min(seg_x1, nb[2]))
                        for nb in node_boxes
                        if nb[1] - band_y <= float(ay) <= nb[3] + band_y and nb[2] > seg_x0 and nb[0] < seg_x1
                    )
                    merged_occ: list[tuple[float, float]] = []
                    for ox0, ox1 in occ:
                        if merged_occ and ox0 <= merged_occ[-1][1] + 1.0:
                            merged_occ[-1] = (merged_occ[-1][0], max(merged_occ[-1][1], ox1))
                        else:
                            merged_occ.append((ox0, ox1))
                    open_pockets: list[tuple[float, float]] = []
                    cur_x = seg_x0
                    for ox0, ox1 in merged_occ:
                        if ox0 - cur_x >= 24.0:
                            open_pockets.append((cur_x, ox0))
                        cur_x = max(cur_x, ox1)
                    if seg_x1 - cur_x >= 24.0:
                        open_pockets.append((cur_x, seg_x1))
                    best_pocket_w = 0.0
                    for gx0, gx1 in open_pockets:
                        gmx = 0.5 * (gx0 + gx1)
                        tf_p = min(0.90, max(0.10, (gmx - float(ax)) / (float(bx) - float(ax))))
                        if all(abs(tf_p - et) > 0.025 for et in t_list):
                            t_list.append(tf_p)
                        best_pocket_w = max(best_pocket_w, gx1 - gx0)
                    if best_pocket_w >= 28.0:
                        comp_p = self._compactEdgeLabelForSpan(label, max(best_pocket_w - 6.0, 28.0), text_size, text_style, latex)
                        if comp_p != label and all(comp_p != lv for lv, _ in label_variants):
                            label_variants.append((comp_p, True))

            t_fracs = tuple(t_list)
            seg_lo = min(float(ax), float(bx)) if is_horiz else min(float(ay), float(by))
            seg_hi = max(float(ax), float(bx)) if is_horiz else max(float(ay), float(by))

            for eff_lbl, is_wrapped in label_variants:
                for tf in t_fracs:
                    px = float(ax) + tf * (float(bx) - float(ax))
                    py = float(ay) + tf * (float(by) - float(ay))
                    if is_horiz:
                        both_above = (float(prev_pt[1]) < py - 1e-5) and (float(next_pt[1]) < py - 1e-5)
                        both_below = (float(prev_pt[1]) > py + 1e-5) and (float(next_pt[1]) > py + 1e-5)
                        if both_above and not both_below:
                            side_specs: list[tuple[float, float, TextAnchor, str, str, float]] = [
                                (px, py + gap, 'middle', 'hanging', 'hanging', 0.0),
                                (px, py - gap, 'middle', 'auto', 'text-top', 150.0),
                            ]
                        elif both_below and not both_above:
                            side_specs = [
                                (px, py - gap, 'middle', 'auto', 'text-top', 0.0),
                                (px, py + gap, 'middle', 'hanging', 'hanging', 150.0),
                            ]
                        else:
                            side_specs = [
                                (px, py - gap, 'middle', 'auto', 'text-top', 0.0),
                                (px, py + gap, 'middle', 'hanging', 'hanging', 6.0),
                            ]
                        # If an unbreakable label (e.g. wide inline math) is wider than a short inter-node gap,
                        # also offer a lifted/dropped clearance slot just outside the flanking node tops/bottoms.
                        probe_w, _ = self._measureEdgeLabelSpan(eff_lbl, text_size, text_style, latex)
                        if probe_w > slen - 4.0:
                            span_x0, span_x1 = px - 0.5 * probe_w - 2.0, px + 0.5 * probe_w + 2.0
                            flank_tops = [nb[1] for nb in node_boxes if nb[2] > span_x0 and nb[0] < span_x1 and nb[1] <= py <= nb[3]]
                            flank_bots = [nb[3] for nb in node_boxes if nb[2] > span_x0 and nb[0] < span_x1 and nb[1] <= py <= nb[3]]
                            if flank_tops:
                                clear_top_y = min(flank_tops) - 2.5
                                if clear_top_y < py - gap - 1.0:
                                    side_specs.append((px, clear_top_y, 'middle', 'auto', 'text-top', 48.0 + 0.35 * (py - clear_top_y)))
                            if flank_bots:
                                clear_bot_y = max(flank_bots) + 2.5
                                if clear_bot_y > py + gap + 1.0:
                                    side_specs.append((px, clear_bot_y, 'middle', 'hanging', 'hanging', 62.0 + 0.35 * (clear_bot_y - py)))
                    else:
                        both_right = (float(prev_pt[0]) > px + 1e-5) and (float(next_pt[0]) > px + 1e-5)
                        both_left = (float(prev_pt[0]) < px - 1e-5) and (float(next_pt[0]) < px - 1e-5)
                        if both_right and not both_left:
                            side_specs = [
                                (px - gap, py, 'end', 'middle', 'middle', 0.0),
                                (px + gap, py, 'start', 'middle', 'middle', 150.0),
                            ]
                        elif both_left and not both_right:
                            side_specs = [
                                (px + gap, py, 'start', 'middle', 'middle', 0.0),
                                (px - gap, py, 'end', 'middle', 'middle', 150.0),
                            ]
                        else:
                            side_specs = [
                                (px + gap, py, 'start', 'middle', 'middle', 0.0),
                                (px - gap, py, 'end', 'middle', 'middle', 4.0),
                            ]

                    for side_i, (lx, ly, anc, base_svg, base_tex, side_pen) in enumerate(side_specs):
                        tb = self._flowTextBounds(
                            eff_lbl, lx, ly, text_size, anchor=anc, baseline=base_svg, text_style=text_style, latex=latex
                        )
                        pad_tb = (tb[0] - 2.5, tb[1] - 2.0, tb[2] + 2.5, tb[3] + 2.0)
                        breath_tb = (tb[0] - 8.5, tb[1] - 6.5, tb[2] + 8.5, tb[3] + 6.5)
                        score = side_pen + 34.0 * abs(tf - 0.5) - 0.16 * min(slen, 240.0) + (18.0 if is_wrapped else 0.0)
                        lbl_lo, lbl_hi = (tb[0], tb[2]) if is_horiz else (tb[1], tb[3])
                        lbl_span = lbl_hi - lbl_lo
                        want_len = lbl_span + 18.0
                        if slen < want_len:
                            score += 3.2 * (want_len - slen)
                            if len(segments) > 1 and slen < lbl_span + 6.0:
                                score += 65.0
                        clr_lo = lbl_lo - seg_lo
                        clr_hi = seg_hi - lbl_hi
                        if clr_lo < 8.0:
                            score += 7.5 * (8.0 - max(-12.0, clr_lo))
                        if clr_hi < 8.0:
                            score += 7.5 * (8.0 - max(-12.0, clr_hi))
                        if (
                            milp_hint is not None
                            and len(points) == milp_hint[0]
                            and s_idx == milp_hint[1]
                            and abs(tf - milp_hint[2]) <= 0.04
                            and side_i == milp_hint[3]
                            and is_wrapped == milp_hint[4]
                        ):
                            score -= 55.0
                        for plb in prior_label_boxes:
                            ov_l = self._boxOverlapArea(pad_tb, plb)
                            if ov_l > 0.0:
                                score += 9000.0 + 25.0 * ov_l
                        for nb in node_boxes:
                            ov_n = self._boxOverlapArea(pad_tb, nb)
                            if ov_n > 0.0:
                                score += 2600.0 + 12.0 * ov_n
                        for snb in soft_node_boxes:
                            ov_sn = self._boxOverlapArea(tb, snb)
                            if ov_sn > 0.0:
                                score += 75.0 + 1.2 * ov_sn
                        for pbx in port_boxes:
                            if self._boxOverlapArea(tb, pbx) > 0.0:
                                score += 45.0
                        for e_i, sg_i, qa, qb in all_edge_segs:
                            if e_i == edge_idx and sg_i == s_idx:
                                continue
                            if self._segHitsBox(qa, qb, pad_tb):
                                score += 650.0
                            elif e_i == edge_idx and self._segHitsBox(qa, qb, breath_tb):
                                score += 110.0
                        for ga, gb in group_borders:
                            if self._segHitsBox(ga, gb, tb):
                                score += 1150.0
                            elif self._segHitsBox(ga, gb, pad_tb):
                                score += 360.0
                            elif self._segHitsBox(ga, gb, breath_tb):
                                score += 55.0
                        if score < best_score:
                            best_score = score
                            best_choice = (eff_lbl, lx, ly, anc, base_svg, base_tex, tb)

        assert best_choice is not None
        return best_choice

    def _portPointAtTransverse(self, node_id: str, port: str, t: float) -> Point:
        """Return exact boundary point on ``(node_id, port)`` at transverse coordinate ``t`` (y for E/W, x for N/S)."""
        node = self.nodes[node_id]
        ntype = node["type"]
        cx, cy = float(node["x"]), float(node["y"])
        ft = float(t)

        if ntype in ("rectangle", "stadium"):
            w, h = float(node["w"]), float(node["h"])
            rx = (
                0.5 * min(w, h)
                if ntype == "stadium"
                else min(float(node.get("rx", 0.0)), 0.5 * w, 0.5 * h)
            )
            if port in ("E", "W"):
                dy = max(-0.98 * 0.5 * h, min(0.98 * 0.5 * h, ft - cy))
                flat_h = max(0.0, 0.5 * h - rx)
                if abs(dy) <= flat_h + 1e-6 or rx <= 1e-6:
                    dx = 0.5 * w
                else:
                    rem = min(rx, abs(dy) - flat_h)
                    dx = (0.5 * w - rx) + math.sqrt(max(rx * rx - rem * rem, 0.0))
                return (cx + (dx if port == "E" else -dx), cy + dy)
            dx = max(-0.98 * 0.5 * w, min(0.98 * 0.5 * w, ft - cx))
            flat_w = max(0.0, 0.5 * w - rx)
            if abs(dx) <= flat_w + 1e-6 or rx <= 1e-6:
                dy = 0.5 * h
            else:
                rem = min(rx, abs(dx) - flat_w)
                dy = (0.5 * h - rx) + math.sqrt(max(rx * rx - rem * rem, 0.0))
            return (cx + dx, cy + (dy if port == "S" else -dy))

        if ntype == "circle":
            r = float(node["r"])
            if port in ("E", "W"):
                dy = max(-0.98 * r, min(0.98 * r, ft - cy))
                dx = math.sqrt(max(r * r - dy * dy, 0.0))
                return (cx + (dx if port == "E" else -dx), cy + dy)
            dx = max(-0.98 * r, min(0.98 * r, ft - cx))
            dy = math.sqrt(max(r * r - dx * dx, 0.0))
            return (cx + dx, cy + (dy if port == "S" else -dy))

        if ntype == "ellipse":
            a, b = float(node["a"]), float(node["b"])
            if port in ("E", "W"):
                dy = max(-0.98 * b, min(0.98 * b, ft - cy))
                dx = a * math.sqrt(max(1.0 - (dy / max(b, 1e-6)) ** 2, 0.0))
                return (cx + (dx if port == "E" else -dx), cy + dy)
            dx = max(-0.98 * a, min(0.98 * a, ft - cx))
            dy = b * math.sqrt(max(1.0 - (dx / max(a, 1e-6)) ** 2, 0.0))
            return (cx + dx, cy + (dy if port == "S" else -dy))

        if ntype == "diamond":
            w, h = float(node["w"]), float(node["h"])
            if port in ("E", "W"):
                dy = max(-0.92 * 0.5 * h, min(0.92 * 0.5 * h, ft - cy))
                dx = 0.5 * w * (1.0 - abs(dy) / max(0.5 * h, 1e-6))
                return (cx + (dx if port == "E" else -dx), cy + dy)
            dx = max(-0.92 * 0.5 * w, min(0.92 * 0.5 * w, ft - cx))
            dy = 0.5 * h * (1.0 - abs(dx) / max(0.5 * w, 1e-6))
            return (cx + dx, cy + (dy if port == "S" else -dy))

        if ntype == "parallelogram":
            p1_p, p2_p, p3_p, p4_p = node["points"]
            if port == "E":
                alpha = max(0.04, min(0.96, (ft - float(p1_p[1])) / max(float(p2_p[1]) - float(p1_p[1]), 1e-6)))
                return (
                    float(p1_p[0]) + alpha * (float(p2_p[0]) - float(p1_p[0])),
                    float(p1_p[1]) + alpha * (float(p2_p[1]) - float(p1_p[1])),
                )
            if port == "W":
                alpha = max(0.04, min(0.96, (ft - float(p4_p[1])) / max(float(p3_p[1]) - float(p4_p[1]), 1e-6)))
                return (
                    float(p4_p[0]) + alpha * (float(p3_p[0]) - float(p4_p[0])),
                    float(p4_p[1]) + alpha * (float(p3_p[1]) - float(p4_p[1])),
                )
            if port == "N":
                x_lo, x_hi = min(float(p4_p[0]), float(p1_p[0])), max(float(p4_p[0]), float(p1_p[0]))
                return (min(max(ft, x_lo + 3.0), x_hi - 3.0), float(p1_p[1]))
            x_lo, x_hi = min(float(p3_p[0]), float(p2_p[0])), max(float(p3_p[0]), float(p2_p[0]))
            return (min(max(ft, x_lo + 3.0), x_hi - 3.0), float(p2_p[1]))

        return self.getPort(node_id, port)  # type: ignore[arg-type]

    def _portWallRange(self, node_id: str, port: str, slot_count: int, t_cur: float) -> tuple[float, float]:
        """Return the corner-safe usable transverse interval of face ``port`` (always containing ``t_cur``)."""
        ax = 1 if port in ("E", "W") else 0
        node = self.nodes[node_id]
        ntype = node["type"]
        c_t = float(node["y"] if ax == 1 else node["x"])

        if ntype == "rectangle":
            span = float(node["h"] if ax == 1 else node["w"])
            rx = min(float(node.get("rx", 0.0)), 0.5 * float(node["w"]), 0.5 * float(node["h"]))
            corner_clear = max(rx + 3.5, 5.5)
            half = max(0.0, 0.5 * span - corner_clear)
            s_lo, s_hi = c_t - half, c_t + half
        elif ntype == "stadium":
            w_s, h_s = float(node["w"]), float(node["h"])
            if (port in ("E", "W") and w_s >= h_s - 1e-6) or (port in ("N", "S") and h_s > w_s + 1e-6):
                r_cap = 0.5 * (h_s if ax == 1 else w_s)
                cap_frac = 0.48 if slot_count <= 1 else 0.68
                s_lo, s_hi = c_t - cap_frac * r_cap, c_t + cap_frac * r_cap
            else:
                r_cap = 0.5 * min(w_s, h_s)
                flat_half = max(0.0, 0.5 * abs(w_s - h_s) + 0.15 * r_cap)
                s_lo, s_hi = c_t - flat_half, c_t + flat_half
        elif ntype == "circle":
            r = float(node["r"])
            r_frac = 0.50 if slot_count <= 1 else 0.70
            s_lo, s_hi = c_t - r_frac * r, c_t + r_frac * r
        elif ntype == "ellipse":
            rad = float(node["b"] if ax == 1 else node["a"])
            r_frac = 0.50 if slot_count <= 1 else 0.70
            s_lo, s_hi = c_t - r_frac * rad, c_t + r_frac * rad
        elif ntype == "diamond":
            if slot_count <= 1:
                return (t_cur, t_cur)
            span = float(node["h"] if ax == 1 else node["w"])
            s_lo, s_hi = c_t - 0.68 * (0.5 * span), c_t + 0.68 * (0.5 * span)
        elif ntype == "parallelogram":
            p1_p, p2_p, p3_p, p4_p = node["points"]
            if ax == 1:
                h_p = float(node["h"])
                s_lo, s_hi = c_t - 0.40 * h_p, c_t + 0.40 * h_p
            elif port == "N":
                x_lo, x_hi = min(float(p4_p[0]), float(p1_p[0])), max(float(p4_p[0]), float(p1_p[0]))
                s_lo, s_hi = x_lo + 5.0, x_hi - 5.0
            else:
                x_lo, x_hi = min(float(p3_p[0]), float(p2_p[0])), max(float(p3_p[0]), float(p2_p[0]))
                s_lo, s_hi = x_lo + 5.0, x_hi - 5.0
        else:
            return (t_cur, t_cur)
        return (min(s_lo, t_cur), max(s_hi, t_cur))

    def _computeElbowPoints(
        self,
        rec: dict[str, Any],
        from_slot: tuple[int, int],
        to_slot: tuple[int, int],
        prior_segs: Sequence[tuple[Point, Point]],
    ) -> list[Point]:
        """Compute routed orthogonal polyline points for ``rec``."""
        node1, node2 = rec["node1"], rec["node2"]
        fp, tp = rec["from_port"], rec["to_port"]
        p = rec["params"]
        waypoints = p["waypoints"]
        if waypoints:
            return self._simplifyPath([self.getPort(node1, fp), *waypoints, self.getPort(node2, tp)])
        p1 = self._portPointWithSlot(node1, fp, *from_slot)
        p2 = self._portPointWithSlot(node2, tp, *to_slot)
        return self._routeWithObstacles(node1, p1, fp, node2, p2, tp, p["stub"], prior_segs)

    def _emitElbowRecordMarkup(
        self,
        rec: dict[str, Any],
        points: list[Point],
        all_edge_segs: Sequence[tuple[int, int, Point, Point]] = (),
        prior_label_boxes: Sequence[tuple[float, float, float, float]] = (),
    ) -> tuple[list[str], tuple[float, float, float, float], tuple[float, float, float, float] | None]:
        """Render one routed elbow edge record and return ``(svg_elements, bounds, label_bbox)``."""
        node1, node2 = rec["node1"], rec["node2"]
        p = rec["params"]
        color, thickness = p["color"], p["thickness"]
        text_color, text_size, text_style = p["text_color"], p["text_size"], p["text_style"]
        arrow_size, arrow_style = p["arrow_size"], p["arrow_style"]
        corner_radius = p["corner_radius"]
        directed, dashed, opacity = p["directed"], p["dashed"], p["opacity"]
        label, label_segment, latex, tooltip = p["label"], p["label_segment"], p["latex"], p["tooltip"]

        saved_len = len(self.contents)
        if len(points) < 2:
            return ([], (0.0, 0.0, 0.0, 0.0), None)

        start, end = self._arrowEnds(directed)
        stroke_points = list(points)
        heads: list[tuple[Number, Number, Number]] = []
        arrow = None
        if start or end:
            style_n, scale, tip_back, line_back = self._arrowMetrics(thickness, arrow_size, arrow_style)
            arrow = (style_n, scale, tip_back)
            if end:
                heads.append((*points[-1], self._tangentAngle(points[-2:], at_end=True)))
                stroke_points[-1] = self._trimBezier(stroke_points[-2:], line_back, at_end=True)[-1]
            if start:
                heads.append((*points[0], self._tangentAngle(points[:2], at_end=False)))
                stroke_points[0] = self._trimBezier(stroke_points[:2], line_back, at_end=False)[0]
        self._emitStroke(f'<path d="{self._roundedPathData(stroke_points, corner_radius)}"', color, thickness, opacity, dashed, 'none', heads, arrow)

        pad_s = max(float(thickness), 3.0)
        pxs = [float(pt[0]) for pt in points]
        pys = [float(pt[1]) for pt in points]
        bx0, by0, bx1, by1 = min(pxs) - pad_s, min(pys) - pad_s, max(pxs) + pad_s, max(pys) + pad_s

        placed_tb: tuple[float, float, float, float] | None = None
        if label is not None:
            milp_placed = rec.get("_milp_placed_label")
            if milp_placed is not None and rec.get("_milp_placed_pts") == points:
                eff_lbl, lx, ly, anchor, baseline, tex_base, tb = milp_placed
            else:
                gap = float(text_size) * float(self.style.label_gap) + float(thickness) / 2.0
                eff_lbl, lx, ly, anchor, baseline, tex_base, tb = self._selectBestElbowLabel(
                    points,
                    label_segment,
                    node1,
                    node2,
                    label,
                    text_size,
                    text_style,
                    latex,
                    gap,
                    all_edge_segs=all_edge_segs,
                    edge_idx=int(rec["idx"]),
                    prior_label_boxes=prior_label_boxes,
                    milp_hint=rec.get("_milp_label_hint"),
                )
            lbl_idx = len(self.contents)
            if latex:
                self.addLaTeX(eff_lbl, lx, ly, scale=text_size / 16, baseline=tex_base, anchor=anchor, color=text_color)
            else:
                self.addText(eff_lbl, lx, ly, text_color, baseline=baseline, anchor=anchor, size=text_size, style=text_style)
                self._applyEdgeLabelHalo(lbl_idx)
            placed_tb = tb
            bx0, by0, bx1, by1 = min(bx0, tb[0]), min(by0, tb[1]), max(bx1, tb[2]), max(by1, tb[3])

        hit_w = max(12.0, float(thickness) + 8.0)
        hit_el = f'<path d="{self._roundedPathData(points, corner_radius)}" stroke="#000000" stroke-opacity="0" stroke-width="{hit_w:.1f}" fill="none"/>'
        self._wrapFlowTooltip(saved_len, tooltip, default_header=label, latex_header=latex, accent_color=color, hit_element=hit_el)
        emitted = list(self.contents[saved_len:])
        del self.contents[saved_len:]
        return (emitted, (bx0, by0, bx1, by1), placed_tb)

    def addElbowEdge(self, node1: str, node2: str, from_port: Port | None = None, to_port: Port | None = None, waypoints: Sequence[Point] | None = None, label: Any | None = None, label_segment: int | Literal['longest'] = 'longest', stub: Number | None = None, corner_radius: Number | None = None, color: Color | None = None, thickness: Number | None = None, dashed: bool = False, directed: Directed | None = None, opacity: Number = 1, text_color: Color | None = None, text_size: Number | None = None, text_style: str | None = None, arrow_size: Number | None = None, latex: bool = False, *, arrow_style: ArrowStyle | None = None, tooltip: str | tuple[str | None, str] | None = None) -> list[Point]:
        """Connect two nodes with an obstacle-aware orthogonal (elbow) edge.

        When ``waypoints`` is omitted, automatic routing avoids intervening
        nodes, spreads multiple edges sharing the same cardinal face, and places
        labels on the outward side of loops and bends. Waypoints (when non-empty)
        override automatic routing and are followed literally.
        """
        if node1 == node2:
            raise KeyError('can not add self edge using addElbowEdge - use addSelfEdge instead')
        if from_port is not None and from_port.upper() not in self._PORT_ANGLES:
            raise ValueError(f"invalid port {from_port!r}: supported ports are N, S, E, W")
        if to_port is not None and to_port.upper() not in self._PORT_ANGLES:
            raise ValueError(f"invalid port {to_port!r}: supported ports are N, S, E, W")
        if self._batch_depth == 0:
            self._requireNode(node1, node2)

        eff_directed: Directed = (True if self.style.directed is None else self.style.directed) if directed is None else directed
        color, thickness, text_color, text_size, arrow_size, arrow_style = self._edgeDefaults(color, thickness, text_color, text_size, arrow_size, arrow_style)
        stub = self.style.stub if stub is None else stub
        corner_radius = self.style.corner_radius if corner_radius is None else corner_radius

        wp_list = [(float(a), float(b)) for (a, b) in waypoints] if waypoints else []
        if self._batch_depth > 0:
            f_port = (from_port or "E").upper()
            t_port = (to_port or "W").upper()
        elif wp_list:
            n1, n2 = self.nodes[node1], self.nodes[node2]
            f_port = (from_port or self._portFacing(n1['x'], n1['y'], *wp_list[0])).upper()
            t_port = (to_port or self._portFacing(n2['x'], n2['y'], *wp_list[-1])).upper()
        elif self.solver == "milp":
            auto1, auto2 = self._autoPorts(node1, node2)
            f_port = (from_port or auto1).upper()
            t_port = (to_port or auto2).upper()
        else:
            f_port, t_port = self._chooseElbowPorts(node1, node2, from_port, to_port, stub, label=label, text_size=text_size)

        rec_idx = len(self._elbow_records)
        rec: dict[str, Any] = {
            "idx": rec_idx,
            "node1": node1,
            "node2": node2,
            "orig_from_port": from_port,
            "orig_to_port": to_port,
            "from_port": f_port,
            "to_port": t_port,
            "auto_ports": not bool(wp_list),
            "from_slot": (0, 1),
            "to_slot": (0, 1),
            "segments": [],
            "points": [],
            "content_start": len(self.contents),
            "content_end": len(self.contents),
            "params": {
                "waypoints": wp_list,
                "label": label,
                "label_segment": label_segment,
                "stub": stub,
                "corner_radius": corner_radius,
                "color": color,
                "thickness": thickness,
                "dashed": dashed,
                "directed": eff_directed,
                "opacity": opacity,
                "text_color": text_color,
                "text_size": text_size,
                "text_style": text_style,
                "arrow_size": arrow_size,
                "arrow_style": arrow_style,
                "latex": latex,
                "tooltip": tooltip,
            },
        }
        self._elbow_records.append(rec)
        if self._batch_depth > 0:
            return rec["points"]

        if self.solver == "milp":
            self._milp_dirty = True
            p1_init = self.getPort(node1, f_port)  # type: ignore[arg-type]
            p2_init = self.getPort(node2, t_port)  # type: ignore[arg-type]
            rec["points"] = (
                self._simplifyPath([p1_init, *wp_list, p2_init]) if wp_list else [p1_init, p2_init]
            )
            rec["segments"] = list(zip(rec["points"][:-1], rec["points"][1:]))
            return rec["points"]

        self._routeElbowRecords()

        if len(rec["points"]) < 2:
            self._elbow_records.pop()
            return rec["points"]

        self._syncElbowMarkupAndLabels()
        return rec["points"]

    def _syncElbowMarkupAndLabels(self) -> None:
        """Emit or update SVG markup and collision-free labels for all elbow records, reusing unchanged entries."""
        if not self._elbow_records:
            self._syncFlowBounds()
            return
        all_edge_segs: list[tuple[int, int, Point, Point]] = [
            (-1, s_i, sa, sb) for s_i, (sa, sb) in enumerate(self._static_edge_segs)
        ]
        for cur_rec in self._elbow_records:
            e_i = int(cur_rec["idx"])
            for s_i, (sa, sb) in enumerate(cur_rec["segments"]):
                all_edge_segs.append((e_i, s_i, sa, sb))

        n_nodes_now = len(self.nodes)
        n_segs_now = len(all_edge_segs)
        running_label_boxes: list[tuple[float, float, float, float]] = list(self._static_label_boxes)
        shift_delta = 0

        for cur_rec in self._elbow_records:
            if shift_delta != 0:
                cur_rec["content_start"] = int(cur_rec["content_start"]) + shift_delta
                cur_rec["content_end"] = int(cur_rec["content_end"]) + shift_delta

            pts_cur = cur_rec["points"]
            has_lbl = cur_rec["params"]["label"] is not None
            can_reuse = False
            if "cached_emitted" in cur_rec and cur_rec.get("cached_pts") == pts_cur:
                if not has_lbl:
                    can_reuse = True
                elif (
                    cur_rec.get("cached_n_nodes") == n_nodes_now
                    and cur_rec.get("cached_prior_lbls") == running_label_boxes
                ):
                    prev_n_segs = int(cur_rec.get("cached_n_segs", 0))
                    prev_tb = cur_rec.get("cached_lbl_tb")
                    if (
                        prev_tb is not None
                        and n_segs_now >= prev_n_segs
                        and cur_rec.get("cached_seg_head") == all_edge_segs[:prev_n_segs]
                    ):
                        e_idx = int(cur_rec["idx"])
                        hit_new = any(
                            (e_i != e_idx) and self._segHitsBox(qa, qb, prev_tb)
                            for e_i, _, qa, qb in all_edge_segs[prev_n_segs:]
                        )
                        if not hit_new:
                            can_reuse = True

            if can_reuse:
                emitted_r = cur_rec["cached_emitted"]
                bounds_r = cur_rec["bounds"]
                lbl_tb = cur_rec.get("cached_lbl_tb")
            else:
                prior_snap = list(running_label_boxes) if has_lbl else []
                emitted_r, bounds_r, lbl_tb = self._emitElbowRecordMarkup(
                    cur_rec,
                    pts_cur,
                    all_edge_segs=all_edge_segs,
                    prior_label_boxes=running_label_boxes,
                )
                cur_rec["cached_emitted"] = emitted_r
                cur_rec["cached_pts"] = list(pts_cur)
                cur_rec["cached_lbl_tb"] = lbl_tb
                if has_lbl:
                    cur_rec["cached_n_nodes"] = n_nodes_now
                    cur_rec["cached_prior_lbls"] = prior_snap
                    cur_rec["cached_n_segs"] = n_segs_now
                    cur_rec["cached_seg_head"] = list(all_edge_segs)

            if lbl_tb is not None:
                running_label_boxes.append(lbl_tb)
            cur_rec["bounds"] = bounds_r

            c0, c1 = int(cur_rec["content_start"]), int(cur_rec["content_end"])
            if not can_reuse or (c1 - c0) != len(emitted_r):
                delta = len(emitted_r) - (c1 - c0)
                self.contents[c0:c1] = emitted_r
                cur_rec["content_end"] = c0 + len(emitted_r)
                shift_delta += delta

        self._syncFlowBounds()

    def _rebuildAllElbows(self) -> None:
        """Recompute ports, shared slots, obstacle routes, and labels across all elbow edges."""
        self._milp_dirty = False
        if not self._elbow_records:
            self._syncFlowBounds()
            return
        all_records = list(self._elbow_records)
        for r in all_records:
            self._requireNode(r["node1"], r["node2"])
        end_pos = len(self.contents)
        for r in all_records:
            r["points"].clear()
            r["segments"] = []
            r["from_slot"] = (0, 1)
            r["to_slot"] = (0, 1)
            if int(r["content_end"]) == int(r["content_start"]):
                r["content_start"] = end_pos
                r["content_end"] = end_pos
            r.pop("cached_emitted", None)
            r.pop("_milp_label_hint", None)
            r.pop("_milp_placed_label", None)
            r.pop("_milp_placed_pts", None)
            r.pop("_vpsc_label_spec", None)

        if self.solver == "milp":
            for idx_e, r in enumerate(all_records):
                r["idx"] = idx_e
                p = r["params"]
                wp_list = p["waypoints"]
                orig_fp, orig_tp = r.get("orig_from_port"), r.get("orig_to_port")
                if wp_list:
                    n1, n2 = self.nodes[r["node1"]], self.nodes[r["node2"]]
                    r["from_port"] = (orig_fp or self._portFacing(n1["x"], n1["y"], *wp_list[0])).upper()
                    r["to_port"] = (orig_tp or self._portFacing(n2["x"], n2["y"], *wp_list[-1])).upper()
                else:
                    auto1, auto2 = self._autoPorts(r["node1"], r["node2"])
                    r["from_port"] = (orig_fp or auto1).upper()
                    r["to_port"] = (orig_tp or auto2).upper()
            self._elbow_records = all_records
            _flow_milp.solve_all_elbows_milp(self)
            self._syncElbowMarkupAndLabels()
            return

        self._elbow_records = []
        for idx_e, r in enumerate(all_records):
            r["idx"] = idx_e
            p = r["params"]
            wp_list = p["waypoints"]
            orig_fp, orig_tp = r.get("orig_from_port"), r.get("orig_to_port")
            if wp_list:
                n1, n2 = self.nodes[r["node1"]], self.nodes[r["node2"]]
                r["from_port"] = (orig_fp or self._portFacing(n1["x"], n1["y"], *wp_list[0])).upper()
                r["to_port"] = (orig_tp or self._portFacing(n2["x"], n2["y"], *wp_list[-1])).upper()
            else:
                r["from_port"], r["to_port"] = self._chooseElbowPorts(
                    r["node1"],
                    r["node2"],
                    orig_fp,
                    orig_tp,
                    p["stub"],
                    label=p["label"],
                    text_size=p["text_size"],
                )
            self._elbow_records.append(r)
            self._routeElbowRecords()

        self._syncElbowMarkupAndLabels()

    # Declarative zero-coordinate auto-layout helpers (implemented in _flow_layouts.py)
    _normalizeLayoutNode = _flow_layouts._normalizeLayoutNode
    _resolveLayoutShapeAndBox = _flow_layouts._resolveLayoutShapeAndBox
    _unifyAutoShapes = _flow_layouts._unifyAutoShapes
    _distributeExtents = _flow_layouts._distributeExtents
    _emitNodeFromDict = _flow_layouts._emitNodeFromDict
    _resolveFlowGaps = _flow_layouts._resolveFlowGaps
    addRow = _flow_layouts.addRow
    addColumn = _flow_layouts.addColumn
    addGrid = _flow_layouts.addGrid
    _isDarkFlowTheme = _flow_layouts._isDarkFlowTheme
    _resolveGroupPalette = _flow_layouts._resolveGroupPalette
    _insertBackgroundGroupMarkup = _flow_layouts._insertBackgroundGroupMarkup
    _unpackGroupPad = _flow_layouts._unpackGroupPad
    addGroup = _flow_layouts.addGroup
    _normalizeEdgeSpecs = _flow_layouts._normalizeEdgeSpecs
    _emitNormalizedEdge = _flow_layouts._emitNormalizedEdge
    _assignDagRanks = _flow_layouts._assignDagRanks
    _projectOrderedCenters = _flow_layouts._projectOrderedCenters
    addDag = _flow_layouts.addDag
    addSwimlanes = _flow_layouts.addSwimlanes

