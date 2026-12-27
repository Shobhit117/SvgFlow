"""Self-contained interactive HTML reports (:class:`HtmlReport`).

:class:`HtmlReport` writes **one** HTML file with every plot embedded as inline
SVG, a small amount of inline CSS and vanilla JavaScript: no external
scripts, stylesheets, fonts or images, so the file can be e-mailed, archived
or opened offline. Each tab holds one :class:`~svgflow.DataFramePlots` or an
ordered narrative sequence of sections, KPI banners, prose, equations, sortable
tables, and static or interactive figures.
"""

from __future__ import annotations

import html
import os
import re
from typing import Any, Iterable, Literal, Mapping, Sequence
from xml.sax.saxutils import escape as xml_escape

from ._html_runtime import _SYSTEM_FONT_STACK, _TOOLTIP_CSS, _SHARED_JS, build_html_page, pack_text, svg_field
from ._palettes import Color, Number
from .canvas import Canvas, _tooltip_attrs, font_face_css
from .dataframe_plots import DataFramePlots
from .external_figures import uniquify_svg_ids
from .flow import FlowStyle
from .images import image_data_uri
from .katex_bundle import (
    approx_math_plain_text,
    collect_math_tex,
    format_html_segments,
    format_markdown_html_segments,
    has_math_tokens,
    scan_markup_math_and_tips,
    strip_inline_code_spans,
    strip_inline_markdown,
    strip_outer_math_delimiters,
    upgrade_svg_math_text,
)
from .numbering import (
    BibEntry,
    CaptionPosition,
    NumberingMode,
    RefBook,
    RefEntry,
    format_url_label,
    normalize_numbering_mode,
)
from .plot import PlotStyle
from .report_style import (
    REPORT_THEMES,
    BlockAlign,
    ReportStyle,
    ReportThemeName,
    _CSS,
    _FigureWidthSpec,
    _JS,
    _ReportMaxWidth,
    _color_luminance,
    _mix_hex,
    _normalize_block_align,
    _normalize_figure_width,
    _normalize_report_max_width,
    _parse_hex_rgb,
    _resolve_report_style,
    normalize_report_theme_name,
)
from .tables import TableAlign, TableLines, TableStyle, normalize_table, render_html_table, resolve_table_style
from .text_metrics import FontInput, FontSpec, register_font, resolve_font

class _ReportTab:
    """Internal container for one tab's optional primary explorer and ordered document blocks."""

    def __init__(
        self,
        name: str,
        plots: DataFramePlots | None = None,
        *,
        description: str | None = None,
        anchor_id: str | None = None,
        caption_prefix: str | None = None,
        caption_body: str | None = None,
        align: BlockAlign = "left",
    ) -> None:
        """Store tab metadata, optional primary :class:`DataFramePlots`, and content blocks."""
        self.name = name
        self.plots = plots
        self.description = description if description is not None else (plots.description if plots is not None else None)
        self.anchor_id = anchor_id
        self.caption_prefix = caption_prefix
        self.caption_body = caption_body
        self.align: BlockAlign = align
        self.blocks: list[dict[str, Any]] = []


class HtmlReport:
    """A single, self-contained interactive HTML report of figures, plots and tables.

    Build either a tabbed plot explorer with :meth:`addTab` or a structured
    report combining numbered sections (:meth:`addSection`,
    :meth:`addSubsection`), prose (:meth:`addText`), static or interactive
    figures and raster images (:meth:`addFigure`), and native HTML tables
    (:meth:`addTable`) with automatic ``Figure N`` / ``Table N`` captions and
    clickable ``{ref:label}`` cross-references. :meth:`save` writes one UTF-8
    ``.html`` file with no external dependencies.
    """

    def __init__(
        self,
        title: str,
        *,
        description: str | None = None,
        footer: str | None = "Generated with SvgFlow",
        theme: ReportThemeName | None = None,
        style: ReportStyle | ReportThemeName | None = None,
        font: FontInput | None = None,
        tooltips: bool = True,
        numbering: NumberingMode = "flat",
        toc: bool | Literal["auto"] = "auto",
        toc_title: str = "Contents",
        references: Mapping[str, Any] | Iterable[Any] | None = None,
        auto_references: bool = True,
        references_title: str = "References",
        references_tab: bool | Literal["auto"] = "auto",
        math: bool = True,
        markdown: bool = True,
        max_width: _ReportMaxWidth = "auto",
        figure_width: _FigureWidthSpec = None,
        figure_align: BlockAlign = "left",
        table_align: BlockAlign = "left",
    ) -> None:
        """Create an empty report with a page ``title``, optional ``description``, ``theme``/``style``, ``font``, ``numbering``, ``toc``, ``references``, ``math``, ``markdown``, ``max_width``, ``figure_width`` and default alignments."""
        if toc != "auto" and not isinstance(toc, bool):
            raise ValueError("toc must be True, False or 'auto'")
        if references_tab != "auto" and not isinstance(references_tab, bool):
            raise ValueError("references_tab must be True, False or 'auto'")
        norm_max_w = _normalize_report_max_width(max_width)
        _normalize_figure_width(figure_width, param_name="figure_width")
        norm_fig_al = _normalize_block_align(figure_align, "figure_align")
        norm_tbl_al = _normalize_block_align(table_align, "table_align")
        resolved_style, is_custom_theme = _resolve_report_style(style, theme, font=font)
        self.title, self.description, self.footer = title, description, footer
        self.style: ReportStyle = resolved_style
        self._has_custom_theme: bool = is_custom_theme
        self.font: str | None = resolved_style.font
        self.tooltips = bool(tooltips)
        self.numbering = normalize_numbering_mode(numbering)
        self.toc: bool | Literal["auto"] = toc
        self.toc_title = str(toc_title)
        self.auto_references = bool(auto_references)
        self.references_title = str(references_title)
        self.references_tab: bool | Literal["auto"] = references_tab
        self.math = bool(math)
        self.markdown = bool(markdown)
        self.max_width: str = norm_max_w
        self.figure_width: _FigureWidthSpec = figure_width
        self.figure_align: BlockAlign = norm_fig_al
        self.table_align: BlockAlign = norm_tbl_al
        self._refs = RefBook(self.numbering)
        self._tabs: list[_ReportTab] = []
        self._anchor_seq = 0
        if references is not None:
            self.addReferences(references)

    @classmethod
    def themes(cls) -> list[str]:
        """Return all built-in HTML report theme preset names."""
        return ReportStyle.themes()

    def registerFont(
        self,
        name: str,
        regular: str | os.PathLike[str],
        bold: str | os.PathLike[str] | None = None,
        italic: str | os.PathLike[str] | None = None,
        bold_italic: str | os.PathLike[str] | None = None,
        *,
        family: str | None = None,
        embed: bool = True,
        make_default: bool = False,
    ) -> FontSpec:
        """Register a TTF/OTF/WOFF font and optionally set it as this report's default font."""
        spec = register_font(name, regular, bold, italic, bold_italic, family=family, embed=embed)
        if make_default:
            self.font = spec.name
            self.style = self.style.copy(font=spec.name)
        return spec

    def _nextAnchor(self, prefix: str) -> str:
        """Generate a unique DOM ``id`` for sections, figures and tables."""
        self._anchor_seq += 1
        return f"sf-{prefix}-{self._anchor_seq}"

    def _currentTab(self) -> tuple[int, _ReportTab]:
        """Return ``(tab_index, tab)`` for the active tab, creating a default view if empty."""
        if not self._tabs:
            self._tabs.append(_ReportTab(self.title or "Report"))
        return len(self._tabs) - 1, self._tabs[-1]

    def ref(self, label: str) -> str:
        """Return resolved reference text (e.g. ``'Table 1'``) or a forward ``'{ref:label}'`` token."""
        return self._refs.ref_token_or_text(label)

    def cite(self, keys: str | Sequence[str]) -> str:
        """Return a ``'{cite:...}'`` inline IEEE citation token for one or more reference keys."""
        return self._refs.cite_token(keys)

    def addReference(self, key: str, text: str, *, url: str | None = None) -> "HtmlReport":
        """Register one reference entry under ``key`` with display ``text`` and an optional ``url``."""
        self._refs.add_reference(key, text, url=url)
        return self

    def addReferences(self, entries: Mapping[str, Any] | Iterable[Any]) -> "HtmlReport":
        """Register multiple references from a mapping (``{key: text}`` or ``{key: (text, url)}``) or sequence."""
        self._refs.add_references(entries)
        return self

    def addReferencesSection(
        self,
        title: str | None = None,
        *,
        level: int = 1,
        label: str | None = None,
        numbered: bool | None = False,
    ) -> "HtmlReport":
        """Place the numbered IEEE References section explicitly at the current position in the active tab.

        When omitted and ``auto_references=True`` (default), a References
        section is appended automatically at the end of the report whenever any
        references have been registered.
        """
        sec_title = self.references_title if title is None else str(title)
        self.addSection(sec_title, level=level, label=label, numbered=numbered)
        _, tab = self._currentTab()
        tab.blocks.append({"kind": "references"})
        return self

    def addTab(
        self,
        plots: DataFramePlots | None = None,
        name: str | None = None,
        *,
        description: str | None = None,
        caption: str | None = None,
        label: str | None = None,
        numbered: bool | None = None,
        align: BlockAlign | None = None,
        position: BlockAlign | None = None,
    ) -> "HtmlReport":
        """Append a tab (holding ``plots`` or subsequent sections/figures/tables) and return ``self``."""
        if plots is not None and not isinstance(plots, DataFramePlots):
            raise TypeError("addTab expects a DataFramePlots instance (or None for a custom block tab)")
        if align is not None and position is not None and align != position:
            raise ValueError("pass either align or position, not both")
        raw_al = align if align is not None else position
        eff_align = _normalize_block_align(raw_al, "align") if raw_al is not None else self.figure_align
        resolved_name = name or (plots.name if plots is not None else None) or f"Table {len(self._tabs) + 1}"
        if any(resolved_name == existing.name for existing in self._tabs):
            raise ValueError(f"duplicate tab name {resolved_name!r}")
        tab_idx = len(self._tabs)
        anchor_id = self._nextAnchor("fig") if (caption is not None or label is not None or numbered is True) else None
        _, prefix, _ = self._refs.allocate(
            "figure",
            caption,
            label=label,
            numbered=numbered,
            tab_index=tab_idx,
            anchor_id=anchor_id,
        )
        self._tabs.append(
            _ReportTab(
                resolved_name,
                plots,
                description=description,
                anchor_id=anchor_id,
                caption_prefix=prefix,
                caption_body=caption,
                align=eff_align,
            )
        )
        return self

    def addSection(
        self,
        title: str,
        *,
        level: int = 1,
        label: str | None = None,
        numbered: bool | None = None,
    ) -> "HtmlReport":
        """Append a numbered section heading (``level`` 1, 2 or 3) to the current tab."""
        tab_idx, tab = self._currentTab()
        anchor_id = self._nextAnchor("sec")
        rec = self._refs.add_section(
            title,
            level=level,
            label=label,
            numbered=numbered,
            anchor_id=anchor_id,
        )
        if label and label in self._refs.labels:
            self._refs.labels[label].tab_index = tab_idx
        tab.blocks.append({
            "kind": "section",
            "level": level,
            "num": rec.number,
            "title": title,
            "id": anchor_id,
        })
        return self

    def addSubsection(
        self,
        title: str,
        *,
        label: str | None = None,
        numbered: bool | None = None,
    ) -> "HtmlReport":
        """Append a level-2 numbered subsection heading (e.g. ``1.1``) to the current tab."""
        return self.addSection(title, level=2, label=label, numbered=numbered)

    def addText(self, text: str | Sequence[str]) -> "HtmlReport":
        """Append one or more prose paragraphs (supporting ``{ref:label}`` links) to the current tab."""
        _, tab = self._currentTab()
        paragraphs = [str(text)] if isinstance(text, str) else [str(p) for p in text]
        expanded: list[str] = []
        for p in paragraphs:
            parts = p.split("\n\n") if "\n\n" in p else [p]
            expanded.extend(s.strip() for s in parts if s.strip())
        if expanded:
            tab.blocks.append({"kind": "text", "paragraphs": expanded})
        return self

    def addKpis(
        self,
        items: Sequence[Any] | Mapping[str, Any],
        *,
        columns: int | None = None,
    ) -> "HtmlReport":
        """Append an executive KPI summary card banner to the current tab.

        Each entry in ``items`` may be:

        * a 2-tuple ``(value, label)``, e.g. ``("9,147", "M5 SKUs")``,
        * a 3-tuple ``(value, label, subtext)``, e.g. ``("-4.8%", "Op. Cost vs King's", "p < 0.01")``,
        * a 4-tuple ``(value, label, subtext, tone)`` where ``tone`` is
          ``"positive"``, ``"negative"``, ``"warning"``, ``"neutral"``,
          ``"accent"`` or any CSS color (e.g. ``"#0f766e"``), or
        * a ``dict`` with keys ``"value"``, ``"label"`` and optional
          ``"sub"`` / ``"delta"`` / ``"note"`` and ``"tone"`` / ``"color"``.

        A plain ``{label: value}`` mapping is also accepted. Supports
        ``{ref:label}`` and ``{cite:key}`` tokens inside card text. Returns ``self``.
        """
        if columns is not None and (isinstance(columns, bool) or int(columns) < 1):
            raise ValueError("columns must be a positive integer")
        raw_list: list[Any]
        if isinstance(items, Mapping):
            if "value" in items and "label" in items:
                raw_list = [items]
            else:
                raw_list = [(v, k) for k, v in items.items()]
        elif isinstance(items, Iterable) and not isinstance(items, (str, bytes)):
            raw_list = list(items)
        else:
            raise TypeError("addKpis expects a sequence of (value, label[, sub[, tone]]) tuples or dicts")
        if not raw_list:
            raise ValueError("addKpis requires at least one KPI item")

        cards: list[dict[str, str | None]] = []
        for entry in raw_list:
            if isinstance(entry, Mapping):
                if "value" not in entry or "label" not in entry:
                    raise ValueError("KPI dict items must include 'value' and 'label' keys")
                val = str(entry["value"])
                lbl = str(entry["label"])
                sub_raw = entry.get("sub", entry.get("delta", entry.get("note", entry.get("detail"))))
                sub = None if sub_raw is None else str(sub_raw)
                tone_raw = entry.get("tone", entry.get("color"))
                tone = None if tone_raw is None else str(tone_raw)
            elif isinstance(entry, Sequence) and not isinstance(entry, (str, bytes)):
                seq = tuple(entry)
                if not 2 <= len(seq) <= 4:
                    raise ValueError("KPI tuple items must have 2, 3 or 4 elements: (value, label[, sub[, tone]])")
                val = str(seq[0])
                lbl = str(seq[1])
                sub = None if len(seq) < 3 or seq[2] is None else str(seq[2])
                tone = None if len(seq) < 4 or seq[3] is None else str(seq[3])
            else:
                raise TypeError("each KPI item must be a tuple/list or dict")
            cards.append({"value": val, "label": lbl, "sub": sub, "tone": tone})

        _, tab = self._currentTab()
        tab.blocks.append({
            "kind": "kpis",
            "cards": cards,
            "columns": None if columns is None else int(columns),
        })
        return self

    def addFigure(
        self,
        figure: Any,
        *,
        caption: str | None = None,
        label: str | None = None,
        width: _FigureWidthSpec = None,
        full_width: bool = False,
        numbered: bool | None = None,
        align: BlockAlign | None = None,
        position: BlockAlign | None = None,
    ) -> "HtmlReport":
        """Append a figure (:class:`Canvas`, :class:`Plot`, :class:`Flow`, :class:`Figure`, :class:`DataFramePlots` or raster image).

        By default (``width=None`` / ``"auto"``), figures display at their native
        SVG canvas width (shrinking responsively on narrower viewports). Pass
        ``width="full"`` (or ``width="100%"`` / ``full_width=True``, or set
        ``figure_width="full"`` on :class:`HtmlReport`) to stretch the figure box
        across 100% of the content column width, a positive pixel number (e.g.
        ``width=960``), or a CSS width such as ``"80%"``.

        Raster image sources (file paths, raw bytes, ``data:`` URIs, NumPy
        arrays or PIL images) are embedded as base64 inside an inline SVG canvas
        so they receive the same zoom and PNG/SVG export toolbar with zero
        external dependencies. ``align`` (or alias ``position``) places the
        figure ``"left"`` (default, or ``self.figure_align``), ``"center"`` or
        ``"right"`` within the report column. When ``caption`` or ``label`` is
        provided, the figure is numbered automatically (``Figure 1: ...``, or
        ``Figure 1.1: ...`` when ``numbering="section"``).
        """
        if align is not None and position is not None and align != position:
            raise ValueError("pass either align or position, not both")
        raw_al = align if align is not None else position
        eff_align = _normalize_block_align(raw_al, "align") if raw_al is not None else self.figure_align
        if full_width or width is not None:
            w_mode, w_px, w_css = _normalize_figure_width(width, full_width=full_width)
        else:
            w_mode, w_px, w_css = _normalize_figure_width(self.figure_width)
        tab_idx, tab = self._currentTab()
        anchor_id = self._nextAnchor("fig")
        num_str, prefix, _ = self._refs.allocate(
            "figure",
            caption,
            label=label,
            numbered=numbered,
            tab_index=tab_idx,
            anchor_id=anchor_id,
        )
        if isinstance(figure, DataFramePlots):
            tab.blocks.append({
                "kind": "df_plots",
                "plots": figure,
                "id": anchor_id,
                "prefix": prefix,
                "caption": caption,
                "align": eff_align,
                "w_mode": w_mode,
                "w_px": w_px,
                "w_css": w_css,
            })
            return self
        if isinstance(figure, Canvas):
            canvas = figure
            disp_w = float(canvas.width if w_px is None else w_px)
        else:
            uri, px = image_data_uri(figure)
            if px and px[0] > 0 and px[1] > 0:
                if w_px is not None:
                    cw = float(w_px)
                    ch = cw * px[1] / px[0]
                else:
                    cw, ch = float(px[0]), float(px[1])
            else:
                cw = float(640 if w_px is None else w_px)
                ch = 0.75 * cw
            canvas = Canvas(ch, cw)
            canvas.addImage(uri, 0, 0, cw, ch)
            disp_w = cw
        base_name = f"figure_{num_str}" if num_str else (label or "figure")
        ttl = f"{prefix} {caption}".strip() if (prefix or caption) else self.title
        tab.blocks.append({
            "kind": "svg",
            "canvas": canvas,
            "width": disp_w,
            "w_mode": w_mode,
            "w_css": w_css,
            "id": anchor_id,
            "prefix": prefix,
            "caption": caption,
            "base": base_name,
            "title": ttl,
            "align": eff_align,
        })
        return self

    def addTable(
        self,
        data: Any,
        *,
        caption: str | None = None,
        caption_position: CaptionPosition = "top",
        label: str | None = None,
        numbered: bool | None = None,
        headers: Sequence[str] | bool | None = None,
        columns: Sequence[str] | None = None,
        align: TableAlign | Sequence[TableAlign] | Mapping[Any, TableAlign] | None = None,
        position: BlockAlign | None = None,
        table_align: BlockAlign | None = None,
        decimals: int | None = 2,
        formats: Mapping[Any, Any] | Sequence[Any] | None = None,
        missing: str = "\u2014",
        sortable: bool = True,
        searchable: bool | Literal["auto"] = "auto",
        export_csv: bool = True,
        max_height: Number | None = None,
        style: TableStyle | None = None,
        lines: TableLines | None = None,
        header_fill: Color | None = None,
        header_color: Color | None = None,
        row_fill: Color | None = None,
        stripe_fill: Color | None = None,
        text_color: Color | None = None,
        line_color: Color | None = None,
        header_line_color: Color | None = None,
        outer_border: Color | None = None,
        thickness: Number | None = None,
        header_thickness: Number | None = None,
        outer_thickness: Number | None = None,
        corner_radius: Number | None = None,
        row_lines: bool | None = None,
        col_lines: bool | None = None,
        outer_lines: bool | None = None,
        header_line: bool | None = None,
        font_size: Number | None = None,
        header_size: Number | None = None,
        font: FontInput | None = None,
        pad_x: Number | None = None,
        pad_y: Number | None = None,
        bold_rows: Sequence[int] | None = None,
        row_fills: Mapping[int, Color] | None = None,
    ) -> "HtmlReport":
        """Append a styled native HTML ``<table>`` with optional ``Table N:`` caption and sorting.

        Accepts DataFrames, column ``dict`` mappings, lists of row ``dict``
        mappings, or 2D sequences, and shares the same :class:`~svgflow.TableStyle`
        and inline rule/color/padding customization options as
        :meth:`Canvas.addTable` and :meth:`Slide.addTable`. ``align`` controls
        per-column cell text alignment, while ``position`` (or ``table_align``)
        places the table block ``"left"`` (default, or ``self.table_align``),
        ``"center"`` or ``"right"`` within the report column.
        """
        if position is not None and table_align is not None and position != table_align:
            raise ValueError("pass either position or table_align, not both")
        raw_tbl_pos = position if position is not None else table_align
        eff_tbl_align = _normalize_block_align(raw_tbl_pos, "position") if raw_tbl_pos is not None else self.table_align
        tab_idx, tab = self._currentTab()
        anchor_id = self._nextAnchor("tbl")
        num_str, prefix, _ = self._refs.allocate(
            "table",
            caption,
            label=label,
            numbered=numbered,
            tab_index=tab_idx,
            anchor_id=anchor_id,
        )
        norm = normalize_table(
            data,
            headers=headers,
            columns=columns,
            align=align,
            decimals=decimals,
            formats=formats,
            missing=missing,
        )
        base_tbl_style = style if style is not None else (self.style.table_style if self._has_custom_theme else None)
        resolved = resolve_table_style(
            base_tbl_style,
            {
                "lines": lines,
                "header_fill": header_fill,
                "header_color": header_color,
                "row_fill": row_fill,
                "stripe_fill": stripe_fill,
                "text_color": text_color,
                "line_color": line_color,
                "header_line_color": header_line_color,
                "outer_border": outer_border,
                "thickness": thickness,
                "header_thickness": header_thickness,
                "outer_thickness": outer_thickness,
                "corner_radius": corner_radius,
                "row_lines": row_lines,
                "col_lines": col_lines,
                "outer_lines": outer_lines,
                "header_line": header_line,
                "font_size": font_size,
                "header_size": header_size,
                "font": font,
                "pad_x": pad_x,
                "pad_y": pad_y,
            },
        )
        base_name = f"table_{num_str}" if num_str else (label or "table")
        tab.blocks.append({
            "kind": "html_table",
            "table": norm,
            "style": resolved,
            "bold_rows": bold_rows,
            "row_fills": row_fills,
            "prefix": prefix,
            "caption": caption,
            "caption_position": caption_position,
            "sortable": sortable,
            "searchable": searchable,
            "export_csv": export_csv,
            "base_name": base_name,
            "max_height": max_height,
            "id": anchor_id,
            "block_align": eff_tbl_align,
        })
        return self

    def addEquation(
        self,
        tex: str | Sequence[str],
        *,
        caption: str | None = None,
        label: str | None = None,
        numbered: bool | None = None,
    ) -> "HtmlReport":
        """Append one or more browser-rendered KaTeX display equations (no local TeX installation required).

        ``tex`` accepts a LaTeX math string (with or without outer ``$$...$$`` /
        ``\\[...\\]`` delimiters) or a sequence of stacked equation strings.
        When ``label``, ``caption`` or ``numbered=True`` is supplied, an
        equation number (e.g. ``(1)`` or ``(1.1)``) is allocated and can be
        referenced via ``{ref:label}``. Returns ``self``.
        """
        raw_eqs = [tex] if isinstance(tex, str) else [str(e) for e in tex if str(e).strip()]
        cleaned = [strip_outer_math_delimiters(e) for e in raw_eqs if strip_outer_math_delimiters(e)]
        if not cleaned:
            raise ValueError("addEquation requires at least one non-empty LaTeX expression")
        tab_idx, tab = self._currentTab()
        anchor_id = self._nextAnchor("eq")
        num_str, prefix, _ = self._refs.allocate(
            "equation",
            caption,
            label=label,
            numbered=numbered,
            tab_index=tab_idx,
            anchor_id=anchor_id,
        )
        tab.blocks.append({
            "kind": "equation",
            "equations": cleaned,
            "id": anchor_id,
            "num": num_str,
            "prefix": prefix,
            "caption": caption,
        })
        return self

    def _formatPlainHtmlWithRefs(self, text: str) -> str:
        """HTML-escape plain ``text`` and turn ``{ref:label}`` and ``{cite:key}`` tokens into clickable ``<a>`` links."""
        escaped = html.escape(text)
        if "{ref:" in escaped:
            def link_fmt(entry: RefEntry) -> str:
                """Format a cross-reference entry as an anchor tag."""
                disp = html.escape(entry.display)
                if entry.anchor_id:
                    t_attr = f' data-sf-tab="{entry.tab_index}"' if entry.tab_index is not None else ""
                    return f'<a class="sf-ref" href="#{html.escape(entry.anchor_id, quote=True)}"{t_attr}>{disp}</a>'
                return disp

            escaped = self._refs.resolve_string(escaped, strict=True, formatter=link_fmt)

        if "{cite:" in escaped:
            def cite_fmt(entries: list[BibEntry]) -> str:
                """Format one or more IEEE citation entries as clickable, hover-previewable bracketed links."""
                parts: list[str] = []
                for e in entries:
                    num_txt = html.escape(str(e.number))
                    tip_attrs = ""
                    if self.tooltips:
                        safe_tip = html.escape(e.tooltip_text, quote=True).replace("\n", "&#10;")
                        safe_hdr = html.escape(f"Reference [{e.number}]", quote=True)
                        tip_attrs = f' data-sf-h="{safe_hdr}" data-sf-tip="{safe_tip}"'
                    if e.anchor_id:
                        t_attr = f' data-sf-tab="{e.tab_index}"' if e.tab_index is not None else ""
                        parts.append(
                            f'<a class="sf-ref sf-cite" href="#{html.escape(e.anchor_id, quote=True)}"{t_attr}{tip_attrs}>{num_txt}</a>'
                        )
                    elif tip_attrs:
                        parts.append(f'<span class="sf-cite"{tip_attrs}>{num_txt}</span>')
                    else:
                        parts.append(num_txt)
                return f'<span class="sf-cite-grp">[{", ".join(parts)}]</span>'

            escaped = self._refs.resolve_citations(escaped, strict=True, formatter=cite_fmt)

        return escaped

    def _formatHtmlWithRefs(self, text: str, *, tex_sink: list[str] | None = None) -> str:
        """Format ``text`` with inline Markdown (when ``markdown=True``), currency-safe KaTeX math, and ``{ref:...}``/``{cite:...}`` links."""
        return format_markdown_html_segments(
            text,
            self._formatPlainHtmlWithRefs,
            enable_math=self.math,
            enable_markdown=self.markdown,
            tex_sink=tex_sink,
            xhtml=False,
        )

    def _formatInlineNoRefs(self, text: str, *, tex_sink: list[str] | None = None) -> str:
        """Format ``text`` with inline Markdown (when ``markdown=True``) and KaTeX math without ``{ref:...}`` link tags."""
        return format_markdown_html_segments(
            text,
            html.escape,
            enable_math=self.math,
            enable_markdown=self.markdown,
            tex_sink=tex_sink,
            xhtml=False,
        )

    def _citeScanChunk(self, text: str) -> str:
        """Strip backtick code spans (when ``markdown=True``) so literal code examples are not scanned as citations."""
        return strip_inline_code_spans(text, enable_math=self.math) if self.markdown else text

    def _plainDisplayString(self, text: str, *, approx_math: bool = False) -> str:
        """Return plain display text with inline Markdown stripped (when ``markdown=True``)."""
        if self.markdown:
            return strip_inline_markdown(text, enable_math=self.math, approx_math=approx_math and self.math)
        if approx_math and self.math and has_math_tokens(text):
            return approx_math_plain_text(text)
        return text

    def _renderEquationHtml(
        self,
        equations: Sequence[str],
        anchor_id: str | None,
        num_str: str | None,
        prefix: str | None,
        caption: str | None,
        *,
        tex_sink: list[str] | None = None,
    ) -> str:
        """Render a styled display equation block with optional ``(N)`` tag and caption."""
        id_attr = f' id="{html.escape(anchor_id, quote=True)}"' if anchor_id else ""
        eq_spans: list[str] = []
        for eq in equations:
            if tex_sink is not None:
                tex_sink.append(eq)
            attr_tex = html.escape(eq, quote=True)
            fb = html.escape(f"$${eq}$$")
            eq_spans.append(f'<span class="sf-math sf-math-disp" data-sf-display="1" data-sf-tex="{attr_tex}">{fb}</span>')
        num_html = f'<span class="sf-eq-num">({html.escape(num_str)})</span>' if num_str else ""
        cap_html = self._formatCaptionHtml(prefix, caption, tex_sink=tex_sink) if caption else None
        cap_el = f'<figcaption class="sf-eq-cap">{cap_html}</figcaption>' if cap_html else ""
        return (
            f'<figure class="sf-eq-block"{id_attr}>'
            f'<div class="sf-eq-row"><div class="sf-eq-body">{"".join(eq_spans)}</div>{num_html}</div>'
            f"{cap_el}</figure>"
        )

    def _renderBibliographyHtml(self, ordered: list[BibEntry], *, tex_sink: list[str] | None = None) -> str:
        """Render an ordered list of IEEE ``[N]`` reference entries with optional external URL links."""
        items: list[str] = ['<ol class="sf-bib">']
        for e in ordered:
            id_attr = f' id="{html.escape(e.anchor_id, quote=True)}"' if e.anchor_id else ""
            url_html = ""
            if e.url:
                safe_href = html.escape(e.url, quote=True)
                safe_lbl = html.escape(format_url_label(e.url))
                url_html = (
                    f'<a class="sf-bib-url" href="{safe_href}" target="_blank" '
                    f'rel="noopener noreferrer">\u2197 {safe_lbl}</a>'
                )
            body_html = self._formatInlineNoRefs(e.text, tex_sink=tex_sink)
            items.append(
                f'<li class="sf-bib-item"{id_attr}>'
                f'<span class="sf-bib-num">[{e.number}]</span>'
                f'<div class="sf-bib-body"><span>{body_html}</span>{url_html}</div>'
                "</li>"
            )
        items.append("</ol>")
        return "".join(items)

    def _formatCaptionHtml(self, prefix: str | None, body: str | None, *, tex_sink: list[str] | None = None) -> str | None:
        """Build HTML markup for an optional ``Figure N:`` / ``Table N:`` / ``Equation N:`` caption."""
        if prefix and body:
            return f'<span class="sf-cap-num">{html.escape(prefix)}</span> {self._formatHtmlWithRefs(body, tex_sink=tex_sink)}'
        if prefix:
            return f'<span class="sf-cap-num">{html.escape(prefix)}</span>'
        if body:
            return self._formatHtmlWithRefs(body, tex_sink=tex_sink)
        return None

    def _resolvePlainTextRefs(self, text: str) -> str:
        """Resolve ``{ref:label}`` and ``{cite:key}`` tokens to plain display text (for TOC and attributes)."""
        out = self._refs.resolve_string(text, strict=True) if "{ref:" in text else text
        return self._refs.resolve_citations(out, strict=True) if "{cite:" in out else out

    def _resolveSvgTextRefs(self, svg: str) -> str:
        """Resolve any ``{ref:label}`` and ``{cite:key}`` placeholders inside an embedded SVG string."""
        if "{ref:" not in svg and "{cite:" not in svg:
            return svg
        tag_or_ref = re.compile(r"(<[^>]*>)|\{ref:([A-Za-z0-9_.:-]+)\}|\{cite:([A-Za-z0-9_.,:\s-]+)\}")

        fo_depth = 0

        def attr_fmt(entry: RefEntry) -> str:
            """Escape reference display text inside an XML attribute."""
            return xml_escape(entry.display, {'"': "&quot;"})

        def cite_attr_fmt(entries: list[BibEntry]) -> str:
            """Escape bracketed citation numbers inside an XML attribute."""
            return xml_escape("[" + ", ".join(str(e.number) for e in entries) + "]", {'"': "&quot;"})

        def cite_tspan_fmt(entries: list[BibEntry]) -> str:
            """Format ``[1, 2]`` inside an inline report SVG with click-to-scroll and hover preview."""
            el_tag = "span" if fo_depth > 0 else "tspan"
            parts: list[str] = []
            for e in entries:
                num_txt = xml_escape(str(e.number))
                href_attr = f' data-sf-href="#{xml_escape(e.anchor_id, {chr(34): "&quot;"})}"' if e.anchor_id else ""
                tab_attr = f' data-sf-tab="{e.tab_index}"' if e.tab_index is not None else ""
                cls = "sf-ref sf-cite" if e.anchor_id else "sf-cite"
                if self.tooltips:
                    t_attrs = _tooltip_attrs(e.tooltip_text, header=f"Reference [{e.number}]", cls=cls)
                    parts.append(f"<{el_tag}{href_attr}{tab_attr}{t_attrs}>{num_txt}</{el_tag}>")
                elif e.anchor_id:
                    parts.append(f'<{el_tag} class="{cls}"{href_attr}{tab_attr}>{num_txt}</{el_tag}>')
                else:
                    parts.append(num_txt)
            return "[" + ", ".join(parts) + "]"

        def sub_chunk(match: re.Match[str]) -> str:
            """Substitute ``{ref:...}`` or ``{cite:...}`` safely inside tags or element text."""
            nonlocal fo_depth
            tag = match.group(1)
            if tag is not None:
                low = tag.lower()
                if low.startswith("<foreignobject") and not low.endswith("/>"):
                    fo_depth += 1
                elif low.startswith("</foreignobject"):
                    fo_depth = max(0, fo_depth - 1)
                out_tag = self._refs.resolve_string(tag, strict=True, formatter=attr_fmt) if "{ref:" in tag else tag
                if "{cite:" in out_tag:
                    out_tag = self._refs.resolve_citations(out_tag, strict=True, formatter=cite_attr_fmt)
                return out_tag
            ref_key = match.group(2)
            if ref_key is not None:
                entry = self._refs.labels.get(ref_key)
                if entry is None:
                    raise KeyError(f"unknown reference label {ref_key!r}")
                disp = xml_escape(entry.display)
                if entry.anchor_id:
                    el_tag = "span" if fo_depth > 0 else "tspan"
                    href_attr = f' data-sf-href="#{xml_escape(entry.anchor_id, {chr(34): "&quot;"})}"'
                    tab_attr = f' data-sf-tab="{entry.tab_index}"' if entry.tab_index is not None else ""
                    return f'<{el_tag} class="sf-ref"{href_attr}{tab_attr}>{disp}</{el_tag}>'
                return disp
            return self._refs.resolve_citations(match.group(0), strict=True, formatter=cite_tspan_fmt)

        return tag_or_ref.sub(sub_chunk, svg)

    @staticmethod
    def _resolveKpiTone(tone: str | None) -> tuple[str | None, str | None]:
        """Resolve a KPI tone name or CSS color into ``(accent_css, subtext_css)``."""
        if not tone:
            return None, None
        key = tone.strip().lower()
        presets: dict[str, tuple[str, str | None]] = {
            "positive": ("#16a34a", "#15803d"),
            "good": ("#16a34a", "#15803d"),
            "success": ("#16a34a", "#15803d"),
            "green": ("#16a34a", "#15803d"),
            "negative": ("#dc2626", "#b91c1c"),
            "bad": ("#dc2626", "#b91c1c"),
            "danger": ("#dc2626", "#b91c1c"),
            "red": ("#dc2626", "#b91c1c"),
            "warning": ("#d97706", "#b45309"),
            "warn": ("#d97706", "#b45309"),
            "amber": ("#d97706", "#b45309"),
            "neutral": ("#64748b", None),
            "muted": ("#64748b", None),
            "slate": ("#64748b", None),
            "accent": ("var(--accent)", None),
        }
        if key in presets:
            return presets[key]
        return tone.strip(), None

    def _renderKpisHtml(
        self,
        cards: Sequence[Mapping[str, str | None]],
        columns: int | None,
        *,
        tex_sink: list[str] | None = None,
    ) -> str:
        """Render a responsive ``.sf-kpis`` banner grid from normalized KPI card dictionaries."""
        if columns is not None:
            grid_style = (
                f' data-sf-kcols="{int(columns)}" style="grid-template-columns:repeat({int(columns)},minmax(0,1fr))"'
            )
        else:
            n_k = len(cards)
            if n_k <= 5:
                auto_cols = max(1, n_k)
            elif n_k in (6, 9):
                auto_cols = 3
            elif n_k % 4 == 0 or n_k in (7, 11):
                auto_cols = 4
            elif n_k % 5 == 0:
                auto_cols = 5
            else:
                auto_cols = min((3, 4, 5), key=lambda c: ((c - (n_k % c)) % c, -c))
            grid_style = f' style="--sf-kpi-cols:{auto_cols}"'
        parts: list[str] = [f'<div class="sf-kpis"{grid_style}>']
        for c in cards:
            accent_css, sub_css = self._resolveKpiTone(c.get("tone"))
            style_vars: list[str] = []
            if accent_css:
                style_vars.append(f"--sf-kpi-accent:{html.escape(accent_css, quote=True)}")
            if sub_css:
                style_vars.append(f"--sf-kpi-sub:{html.escape(sub_css, quote=True)}")
            card_style = f' style="{";".join(style_vars)}"' if style_vars else ""
            val_html = self._formatHtmlWithRefs(c["value"] or "", tex_sink=tex_sink)
            lbl_html = self._formatHtmlWithRefs(c["label"] or "", tex_sink=tex_sink)
            sub_txt = c.get("sub")
            sub_html = f'<div class="sf-kpi-sub">{self._formatHtmlWithRefs(sub_txt, tex_sink=tex_sink)}</div>' if sub_txt else ""
            parts.append(
                f'<div class="sf-kpi"{card_style}>'
                f'<div class="sf-kpi-val">{val_html}</div>'
                f'<div class="sf-kpi-lbl">{lbl_html}</div>'
                f"{sub_html}</div>"
            )
        parts.append("</div>")
        return "".join(parts)

    def _prerenderPlots(self, plots: DataFramePlots) -> list[tuple[list[str], str, set[str], float]]:
        """Pre-render every panel of ``plots`` once before resolving document-wide citations."""
        out: list[tuple[list[str], str, set[str], float]] = []
        saved_style = plots.style
        saved_bg = plots.background
        try:
            if self._has_custom_theme:
                if not getattr(plots, "_explicit_plot_theme", True):
                    plots.style = self.style.plot_style
                    if not getattr(plots, "_explicit_background", True):
                        plots.background = self.style.card_color
                elif not getattr(plots, "_explicit_background", True):
                    card_dark = _color_luminance(self.style.card_color, 1.0) < 0.35
                    plot_dark = _color_luminance(str(plots.background or "#ffffff"), 1.0) < 0.35
                    if card_dark == plot_dark:
                        plots.background = self.style.card_color
            for panel in plots.panels(default_font=self.font):
                svg, used = panel.canvas._svgDocument(embed_fonts=False)
                if self.math:
                    svg = upgrade_svg_math_text(svg)
                out.append((list(panel.labels), svg, used, float(panel.canvas.width)))
        finally:
            plots.style = saved_style
            plots.background = saved_bg
        return out

    def _serializePrerenderedPlots(
        self,
        plots: DataFramePlots,
        raw_panels: list[tuple[list[str], str, set[str], float]],
        id_prefix: str,
        compress: bool,
        fonts: set[str],
        tex_sink: list[str] | None = None,
    ) -> dict[str, Any]:
        """Serialize pre-rendered :class:`DataFramePlots` panels with resolved references/citations."""
        panels = []
        max_w = float(plots.width)
        for p, (labels, raw_svg, used, pw) in enumerate(raw_panels):
            svg = self._resolveSvgTextRefs(raw_svg)
            if self.math and tex_sink is not None:
                for lbl_v in labels:
                    collect_math_tex(lbl_v, tex_sink)
            fonts |= used
            if pw > max_w:
                max_w = pw
            panels.append({"k": labels, **svg_field(uniquify_svg_ids(svg, f"{id_prefix}p{p}"), compress)})
        raw_keys = [str(k) for k in plots.keys]
        disp_keys = plots.keyDisplayLabels
        if self.math and tex_sink is not None:
            for dk in disp_keys:
                collect_math_tex(dk, tex_sink)
        res: dict[str, Any] = {
            "keys": raw_keys,
            "dropdowns": plots.dropdowns,
            "sliders": [str(k) for k in plots.sliders],
            "columns": plots.columns,
            "plotWidth": max_w,
            "panels": panels,
        }
        if disp_keys != raw_keys:
            res["keyLabels"] = disp_keys
            if any(has_math_tokens(dk) for dk in disp_keys):
                res["keyPlainLabels"] = [approx_math_plain_text(dk) if has_math_tokens(dk) else dk for dk in disp_keys]
        return res

    def _scanSvgMath(self, svg: str, tex_sink: list[str]) -> None:
        """Record ``data-sf-tex`` attributes and (when ``self.math`` is True) math tokens inside tooltips."""
        scan_markup_math_and_tips(svg, tex_sink, include_tips=bool(self.math and self.tooltips))

    def _payload(self, compress: bool = False, *, tex_sink: list[str] | None = None) -> tuple[dict[str, Any], set[str]]:
        """Render every tab and document block into the JSON structure consumed by the page script."""
        tabs: list[dict[str, Any]] = []
        fonts: set[str] = set()
        if self.font is not None:
            fonts.add(self.font)

        # Pass 1: pre-render panels/figures once and scan texts in exact reading order
        # so IEEE [1], [2], ... citation numbers follow order of first appearance.
        cite_chunks: list[str] = []
        if self.description:
            cite_chunks.append(self._citeScanChunk(self.description))
        tab_primary_panels: dict[int, list[tuple[list[str], str, set[str], float]]] = {}
        block_svgs: dict[tuple[int, int], tuple[str, set[str]]] = {}
        block_df_panels: dict[tuple[int, int], list[tuple[list[str], str, set[str], float]]] = {}
        explicit_bib_tab: int | None = None
        has_user_sections = False

        for t, tab in enumerate(self._tabs):
            if tab.description:
                cite_chunks.append(self._citeScanChunk(tab.description))
            if tab.plots is not None:
                p_list = self._prerenderPlots(tab.plots)
                tab_primary_panels[t] = p_list
                for _, raw_svg, _, _ in p_list:
                    cite_chunks.append(raw_svg)
                    if tex_sink is not None:
                        self._scanSvgMath(raw_svg, tex_sink)
            if tab.caption_body:
                cite_chunks.append(self._citeScanChunk(tab.caption_body))
            for b, blk in enumerate(tab.blocks):
                bkind = blk["kind"]
                if bkind == "section":
                    has_user_sections = True
                    cite_chunks.append(self._citeScanChunk(str(blk["title"])))
                elif bkind == "text":
                    cite_chunks.extend(self._citeScanChunk(p) for p in blk["paragraphs"])
                elif bkind == "kpis":
                    for card in blk["cards"]:
                        cite_chunks.append(self._citeScanChunk(card["value"] or ""))
                        cite_chunks.append(self._citeScanChunk(card["label"] or ""))
                        if card.get("sub"):
                            cite_chunks.append(self._citeScanChunk(str(card["sub"])))
                elif bkind == "equation":
                    if blk["caption"]:
                        cite_chunks.append(self._citeScanChunk(str(blk["caption"])))
                elif bkind == "html_table":
                    tbl_norm = blk["table"]
                    if tbl_norm.headers is not None:
                        cite_chunks.extend(self._citeScanChunk(str(h)) for h in tbl_norm.headers)
                    for row_cells in tbl_norm.rows:
                        cite_chunks.extend(self._citeScanChunk(c) for c in row_cells)
                    if blk["caption"]:
                        cite_chunks.append(self._citeScanChunk(str(blk["caption"])))
                elif bkind == "svg":
                    raw_svg, used = blk["canvas"]._svgDocument(embed_fonts=False)
                    if self.math:
                        raw_svg = upgrade_svg_math_text(raw_svg)
                    block_svgs[(t, b)] = (raw_svg, used)
                    cite_chunks.append(raw_svg)
                    if tex_sink is not None:
                        self._scanSvgMath(raw_svg, tex_sink)
                    if blk["title"]:
                        cite_chunks.append(self._citeScanChunk(str(blk["title"])))
                    if blk["caption"]:
                        cite_chunks.append(self._citeScanChunk(str(blk["caption"])))
                elif bkind == "df_plots":
                    p_list = self._prerenderPlots(blk["plots"])
                    block_df_panels[(t, b)] = p_list
                    for _, raw_svg, _, _ in p_list:
                        cite_chunks.append(raw_svg)
                        if tex_sink is not None:
                            self._scanSvgMath(raw_svg, tex_sink)
                    if blk["caption"]:
                        cite_chunks.append(self._citeScanChunk(str(blk["caption"])))
                elif bkind == "references" and explicit_bib_tab is None:
                    explicit_bib_tab = t

        ordered_bib = self._refs.assign_citation_numbers(cite_chunks, strict=True)
        auto_append_bib = bool(ordered_bib and explicit_bib_tab is None and self.auto_references and self._tabs)
        if not auto_append_bib:
            use_separate_bib_tab = False
        elif self.references_tab == "auto":
            use_separate_bib_tab = len(self._tabs) > 1
        else:
            use_separate_bib_tab = bool(self.references_tab)

        if explicit_bib_tab is not None:
            bib_tab_idx: int | None = explicit_bib_tab
        elif auto_append_bib:
            bib_tab_idx = len(self._tabs) if use_separate_bib_tab else (len(self._tabs) - 1)
        else:
            bib_tab_idx = None

        for entry in ordered_bib:
            entry.anchor_id = f"sf-bib-{entry.number}" if bib_tab_idx is not None else None
            entry.tab_index = bib_tab_idx
            if self.math and self.tooltips and tex_sink is not None:
                collect_math_tex(entry.tooltip_text, tex_sink)

        # Pass 2: assemble tabs with resolved {ref:...} and {cite:...} markup.
        for t, tab in enumerate(self._tabs):
            if self.math and tex_sink is not None:
                collect_math_tex(self._citeScanChunk(tab.name), tex_sink)
            cand_plain = self._plainDisplayString(tab.name, approx_math=True)
            tab_plain_name = cand_plain if cand_plain != tab.name else None
            raw_tab_desc = self._resolvePlainTextRefs(tab.description) if tab.description else tab.description
            tab_desc = self._plainDisplayString(raw_tab_desc) if raw_tab_desc else raw_tab_desc
            tab_desc_html = self._formatHtmlWithRefs(tab.description, tex_sink=tex_sink) if tab.description else None
            has_rich_desc = bool(
                tab_desc_html
                and any(tok in tab_desc_html for tok in ("sf-math", "sf-ref", "sf-cite", "sf-code", "<strong>", "<em>"))
            )
            if tab.plots is not None:
                tab_obj: dict[str, Any] = {
                    "name": tab.name,
                    "description": tab_desc,
                    **self._serializePrerenderedPlots(tab.plots, tab_primary_panels[t], f"t{t}", compress, fonts, tex_sink),
                }
                if tab_plain_name and tab_plain_name != tab.name:
                    tab_obj["plain_name"] = tab_plain_name
                if has_rich_desc:
                    tab_obj["description_html"] = tab_desc_html
                cap_html = self._formatCaptionHtml(tab.caption_prefix, tab.caption_body, tex_sink=tex_sink)
                if cap_html:
                    tab_obj["caption_html"] = cap_html
                if tab.anchor_id:
                    tab_obj["id"] = tab.anchor_id
                if tab.align != "left":
                    tab_obj["align"] = tab.align
            else:
                tab_obj = {
                    "name": tab.name,
                    "description": tab_desc,
                    "keys": [],
                    "dropdowns": 0,
                    "sliders": [],
                    "columns": None,
                    "plotWidth": 640,
                    "panels": [],
                }
                if tab_plain_name and tab_plain_name != tab.name:
                    tab_obj["plain_name"] = tab_plain_name
                if has_rich_desc:
                    tab_obj["description_html"] = tab_desc_html

            out_blocks: list[dict[str, Any]] = []
            for b, blk in enumerate(tab.blocks):
                bkind = blk["kind"]
                if bkind == "section":
                    resolved_sec = self._resolvePlainTextRefs(str(blk["title"]))
                    plain_sec = self._plainDisplayString(resolved_sec)
                    toc_html = self._formatInlineNoRefs(resolved_sec, tex_sink=tex_sink)
                    sec_item: dict[str, Any] = {
                        "type": "section",
                        "level": blk["level"],
                        "num": blk["num"],
                        "title": plain_sec,
                        "title_html": self._formatHtmlWithRefs(blk["title"], tex_sink=tex_sink),
                        "id": blk["id"],
                    }
                    if any(tok in toc_html for tok in ("sf-math", "sf-code", "<strong>", "<em>")):
                        sec_item["toc_html"] = toc_html
                    out_blocks.append(sec_item)
                elif bkind == "text":
                    p_html = "".join(f"<p>{self._formatHtmlWithRefs(p, tex_sink=tex_sink)}</p>" for p in blk["paragraphs"])
                    out_blocks.append({"type": "text", "html": p_html})
                elif bkind == "kpis":
                    out_blocks.append({
                        "type": "kpis",
                        "html": self._renderKpisHtml(blk["cards"], blk["columns"], tex_sink=tex_sink),
                    })
                elif bkind == "equation":
                    out_blocks.append({
                        "type": "equation",
                        "html": self._renderEquationHtml(
                            blk["equations"],
                            blk["id"],
                            blk["num"],
                            blk["prefix"],
                            blk["caption"],
                            tex_sink=tex_sink,
                        ),
                    })
                elif bkind == "references":
                    if ordered_bib:
                        out_blocks.append({
                            "type": "references",
                            "html": self._renderBibliographyHtml(ordered_bib, tex_sink=tex_sink),
                        })
                elif bkind == "html_table":
                    if blk["style"].font is not None:
                        tfont = resolve_font(blk["style"].font)
                        if tfont is not None:
                            fonts.add(tfont)
                    cap_html = self._formatCaptionHtml(blk["prefix"], blk["caption"], tex_sink=tex_sink)
                    tbl_html = render_html_table(
                        blk["table"],
                        style=blk["style"],
                        bold_rows=blk["bold_rows"],
                        row_fills=blk["row_fills"],
                        caption_html=cap_html,
                        caption_position=blk["caption_position"],
                        sortable=blk["sortable"],
                        searchable=blk["searchable"],
                        export_csv=blk["export_csv"],
                        base_name=blk["base_name"],
                        max_height=blk["max_height"],
                        anchor_id=blk["id"],
                        block_align=blk["block_align"],
                        cell_formatter=lambda cell_txt: self._formatHtmlWithRefs(cell_txt, tex_sink=tex_sink),
                    )
                    out_blocks.append({"type": "html_table", **svg_field(tbl_html, compress)})
                elif bkind == "svg":
                    raw_svg, used = block_svgs[(t, b)]
                    svg = self._resolveSvgTextRefs(raw_svg)
                    if self.math and tex_sink is not None:
                        collect_math_tex(str(blk["title"]), tex_sink)
                    fonts |= used
                    svg_blk: dict[str, Any] = {
                        "type": "svg",
                        "id": blk["id"],
                        "width": blk["width"],
                        "base": blk["base"],
                        "title": self._resolvePlainTextRefs(str(blk["title"])),
                        "caption_html": self._formatCaptionHtml(blk["prefix"], blk["caption"], tex_sink=tex_sink),
                        **svg_field(uniquify_svg_ids(svg, f"t{t}b{b}"), compress),
                    }
                    if blk.get("w_mode") == "full":
                        svg_blk["full_width"] = True
                    elif blk.get("w_css"):
                        svg_blk["css_width"] = blk["w_css"]
                    if blk["align"] != "left":
                        svg_blk["align"] = blk["align"]
                    out_blocks.append(svg_blk)
                elif bkind == "df_plots":
                    ser_df = self._serializePrerenderedPlots(blk["plots"], block_df_panels[(t, b)], f"t{t}b{b}", compress, fonts, tex_sink)
                    if blk.get("w_px") is not None:
                        ser_df["plotWidth"] = float(blk["w_px"])
                    df_blk: dict[str, Any] = {
                        "type": "df_plots",
                        "name": blk["plots"].name or tab.name,
                        "id": blk["id"],
                        "caption_html": self._formatCaptionHtml(blk["prefix"], blk["caption"], tex_sink=tex_sink),
                        **ser_df,
                    }
                    if blk.get("w_mode") == "full":
                        df_blk["full_width"] = True
                    elif blk.get("w_css"):
                        df_blk["css_width"] = blk["w_css"]
                    if blk["align"] != "left":
                        df_blk["align"] = blk["align"]
                    out_blocks.append(df_blk)

            if auto_append_bib and not use_separate_bib_tab and t == len(self._tabs) - 1:
                sec_blk: dict[str, Any] = {
                    "type": "section",
                    "level": 1,
                    "num": None,
                    "title": self.references_title,
                    "title_html": html.escape(self.references_title),
                    "id": "sf-sec-references",
                }
                if not has_user_sections:
                    sec_blk["no_toc"] = True
                out_blocks.append(sec_blk)
                out_blocks.append({
                    "type": "references",
                    "html": self._renderBibliographyHtml(ordered_bib, tex_sink=tex_sink),
                })

            if out_blocks:
                tab_obj["blocks"] = out_blocks

            tabs.append(tab_obj)

        if auto_append_bib and use_separate_bib_tab:
            existing_names = {tb["name"] for tb in tabs}
            ref_tab_name = self.references_title
            if ref_tab_name in existing_names:
                suffix = 2
                while f"{self.references_title} ({suffix})" in existing_names:
                    suffix += 1
                ref_tab_name = f"{self.references_title} ({suffix})"
            ref_sec_blk: dict[str, Any] = {
                "type": "section",
                "level": 1,
                "num": None,
                "title": self.references_title,
                "title_html": html.escape(self.references_title),
                "id": "sf-sec-references",
            }
            if not has_user_sections or self.toc == "auto":
                ref_sec_blk["no_toc"] = True
            tabs.append({
                "name": ref_tab_name,
                "description": None,
                "keys": [],
                "dropdowns": 0,
                "sliders": [],
                "columns": None,
                "plotWidth": 640,
                "panels": [],
                "blocks": [
                    ref_sec_blk,
                    {
                        "type": "references",
                        "html": self._renderBibliographyHtml(ordered_bib, tex_sink=tex_sink),
                    },
                ],
            })

        return {
            "title": self._plainDisplayString(self.title),
            "tooltips": self.tooltips,
            "markdown": self.markdown,
            "toc": self.toc,
            "tocTitle": self.toc_title,
            "tabs": tabs,
        }, fonts

    def _resolveShellMaxWidth(self, payload: Mapping[str, Any]) -> str:
        """Compute the outer CSS ``max-width`` for ``.sf-shell`` from report content when ``max_width='auto'``."""
        if self.max_width != "auto":
            return self.max_width
        tabs = payload.get("tabs") or ()
        has_toc_sec = False
        content_w = 1040.0

        def inspect_df_grid(obj: Mapping[str, Any]) -> None:
            """Update ``content_w`` to accommodate multi-column ``DataFramePlots`` facet grids."""
            nonlocal content_w
            pw = float(obj.get("plotWidth") or 640.0)
            panels = obj.get("panels") or ()
            if not panels:
                return
            dd = int(obj.get("dropdowns") or 0)
            n_keys = len(obj.get("keys") or ())
            cols = obj.get("columns")
            is_multi_grid = (len(panels) > 1 and dd < n_keys) or (cols is not None and int(cols) >= 2)
            if is_multi_grid:
                eff_cols = int(cols) if cols is not None else (3 if (pw <= 460.0 and len(panels) >= 3) else 2)
                if eff_cols >= 3:
                    content_w = max(content_w, 1520.0)
                else:
                    content_w = max(content_w, min(1420.0, 2.0 * pw + 32.0))
            else:
                content_w = max(content_w, min(1320.0, pw))

        for tab in tabs:
            inspect_df_grid(tab)
            for blk in tab.get("blocks") or ():
                btype = blk.get("type")
                if btype == "section" and not blk.get("no_toc"):
                    has_toc_sec = True
                elif btype == "svg":
                    content_w = max(content_w, min(1360.0, float(blk.get("width") or 640.0)))
                elif btype == "df_plots":
                    inspect_df_grid(blk)

        toc_active = (self.toc is True and has_toc_sec) or (self.toc == "auto" and has_toc_sec)
        toc_extra = 264.0 if toc_active else 0.0
        # 96px accounts for left + right outer shell padding (2 * 48px at desktop clamp ceiling).
        shell_px = int(round(content_w + toc_extra + 96.0))
        return f"{shell_px}px"

    def _themeCss(self) -> str:
        """Build a ``:root`` CSS variable override string when a non-default report theme/style is active."""
        if not self._has_custom_theme:
            return ""
        s = self.style
        is_dark = _color_luminance(s.card_color, 1.0) < 0.35
        ctrl_hover = _mix_hex(s.control_border, s.text_color, 0.28)
        acc_border = _mix_hex(s.card_color, s.accent_color, 0.45 if is_dark else 0.32)
        acc_rgb = _parse_hex_rgb(s.accent_color)
        if acc_rgb is not None:
            ar, ag, ab = acc_rgb
            acc_ring = f"rgba({ar},{ag},{ab},{0.26 if is_dark else 0.16})"
            acc_pulse = f"rgba({ar},{ag},{ab},.45)"
            ref_line = f"rgba({ar},{ag},{ab},{0.45 if is_dark else 0.35})"
        else:
            acc_ring = _mix_hex(s.card_color, s.accent_color, 0.22)
            acc_pulse = s.accent_color
            ref_line = _mix_hex(s.card_color, s.accent_color, 0.38)
        card_rgb = _parse_hex_rgb(s.card_color)
        if card_rgb is not None:
            cr, cg, cb = card_rgb
            act_bg = f"rgba({cr},{cg},{cb},.94)"
        else:
            act_bg = str(s.card_color)
        act_hover = _mix_hex(s.card_color, "#ffffff" if is_dark else s.accent_color, 0.08 if is_dark else 0.04)
        return (
            f"\n:root {{ --bg:{s.background}; --card:{s.card_color}; --lb-bg:{s.card_color}; "
            f"--fg:{s.text_color}; --heading:{s.title_color}; --muted:{s.muted_color}; "
            f"--line:{s.line_color}; --ctrl-line:{s.control_border}; --ctrl-hover:{ctrl_hover}; "
            f"--hover-bg:{s.hover_color}; --accent:{s.accent_color}; --accent-soft:{s.accent_soft}; "
            f"--accent-border:{acc_border}; --accent-ring:{acc_ring}; --accent-pulse:{acc_pulse}; "
            f"--ref-line:{ref_line}; --act-bg:{act_bg}; --act-hover:{act_hover}; }}\n"
        )

    def toHtml(self, *, compress: bool = True) -> str:
        """Return the complete HTML document as a string.

        By default (``compress=True``) every plot's SVG is gzip-compressed and
        base64-encoded (typically 4-8x smaller files). Plots are decompressed
        lazily by the browser the first time they are shown, so page start-up
        cost does not grow with the report. Requires a browser with
        ``DecompressionStream`` (Chrome/Edge 80+, Firefox 113+, Safari 16.4+).
        Pass ``compress=False`` to embed plain, greppable SVG markup instead.
        """
        if not self._tabs:
            raise ValueError("the report is empty; call addTab, addSection, addFigure or addTable first")
        tex_sink: list[str] = []
        if self.math:
            collect_math_tex(self._citeScanChunk(self.toc_title), tex_sink)
        payload, fonts = self._payload(compress, tex_sink=tex_sink)
        shell_max_w = html.escape(self._resolveShellMaxWidth(payload), quote=True)
        title_html = self._formatInlineNoRefs(self.title, tex_sink=tex_sink)
        page_title = self._plainDisplayString(self.title, approx_math=True)
        desc = f'\n<p class="sf-desc">{self._formatHtmlWithRefs(self.description, tex_sink=tex_sink)}</p>' if self.description else ""
        footer = (
            f"\n<footer>{self._formatInlineNoRefs(self.footer, tex_sink=tex_sink)}</footer>"
            if self.footer
            else ""
        )
        safe_toc_title = html.escape(self.toc_title)
        body = (
            f'<div class="sf-shell" style="--sf-max-w:{shell_max_w}">\n'
            f"<header>\n<h1>{title_html}</h1>{desc}\n</header>\n"
            '<nav class="sf-tabbar" id="sf-tabbar" hidden>'
            '<button type="button" class="sf-tab-arrow" id="sf-tab-left" title="Scroll tabs left" hidden>\u2039</button>'
            '<div class="sf-tabs" id="sf-tabs" role="tablist"></div>'
            '<button type="button" class="sf-tab-arrow" id="sf-tab-right" title="Scroll tabs right" hidden>\u203a</button>'
            '<select class="sf-tab-jump" id="sf-tab-jump" aria-label="Jump to tab" title="Jump to tab" hidden></select>'
            "</nav>\n"
            '<div class="sf-layout" id="sf-layout">'
            '<aside class="sf-toc" id="sf-toc" aria-label="Table of contents" hidden>'
            f'<div class="sf-toc-hdr"><span class="sf-toc-ttl" id="sf-toc-ttl">{safe_toc_title}</span>'
            '<button type="button" class="sf-toc-close" id="sf-toc-close" title="Collapse sidebar">\u2715</button></div>'
            '<nav class="sf-toc-list" id="sf-toc-list"></nav>'
            "</aside>"
            '<div class="sf-content">'
            f'<button type="button" class="sf-toc-open" id="sf-toc-open" hidden>\u2630 {safe_toc_title}</button>'
            '<main id="sf-main"></main>'
            "</div></div>"
            f"{footer}\n</div>"
        )
        return build_html_page(
            page_title,
            _CSS + self._themeCss(),
            fonts,
            body,
            payload,
            _JS,
            page_font=self.font,
            katex_tex=tex_sink if tex_sink else None,
        )

    def save(self, filename: str | os.PathLike[str], *, compress: bool = True) -> None:
        """Write :meth:`toHtml` to a UTF-8 file (parent directories must exist).

        Plots are gzip-compressed unless ``compress=False``; see :meth:`toHtml`.
        """
        with open(filename, "w", encoding="utf-8") as f:
            f.write(self.toHtml(compress=compress))

    def export(
        self,
        filename: str | os.PathLike[str],
        export_type: Literal["pdf", "png"] | None = None,
        *,
        dpi: int = 192,
        paper_format: str = "A4",
        landscape: bool = False,
        all_tabs: bool = True,
    ) -> None:
        """Export the report to a print-styled vector ``.pdf`` or full-page high-DPI ``.png`` via Playwright.

        Requires the optional ``playwright`` extra (``pip install "svgflow[playwright]"``
        and ``playwright install chromium``). When ``export_type`` is ``None``,
        the format is inferred from ``filename``'s ``.pdf`` or ``.png`` suffix.
        When ``all_tabs=True`` (default), multi-tab reports hydrate and unroll
        every tab sequentially into the exported document.
        """
        from .playwright_export import export_report_playwright

        export_report_playwright(
            self,
            filename,
            export_type=export_type,
            dpi=dpi,
            paper_format=paper_format,
            landscape=landscape,
            all_tabs=all_tabs,
        )
