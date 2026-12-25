"""Self-contained interactive HTML pages of SVG plots.

:class:`HtmlReport` writes **one** HTML file with every plot embedded as inline
SVG, a small amount of inline CSS and vanilla JavaScript: no external
scripts, stylesheets, fonts or images, so the file can be e-mailed, archived
or opened offline. Each tab holds one :class:`~svgflow.DataFramePlots`; its
leading key columns become hierarchical drop-down menus.
"""

from __future__ import annotations

import base64
import gzip
import html
import json
import os
import re
from typing import Any, Iterable, Literal, Mapping, Sequence
from xml.sax.saxutils import escape as xml_escape

from .canvas import Canvas, Color, Number, _tooltip_attrs, font_face_css
from .dataframe_plots import DataFramePlots
from .external_figures import uniquify_svg_ids
from .images import image_data_uri
from .katex_bundle import (
    approx_math_plain_text,
    build_katex_css,
    collect_math_tex,
    format_html_segments,
    has_math_tokens,
    load_katex_js,
    scan_markup_math_and_tips,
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
from .tables import TableAlign, TableLines, TableStyle, normalize_table, render_html_table, resolve_table_style
from .text_metrics import FontInput, FontSpec, get_font, register_font, resolve_font

_SYSTEM_FONT_STACK = 'system-ui, -apple-system, "Segoe UI", Roboto, Helvetica, Arial, sans-serif'

BlockAlign = Literal["left", "center", "right"]
_ReportMaxWidth = Literal["auto", "wide", "full"] | Number | str | None
_FigureWidthSpec = Literal["auto", "full", "100%"] | Number | str | None


def _normalize_figure_width(
    width: _FigureWidthSpec,
    *,
    full_width: bool = False,
    param_name: str = "width",
) -> tuple[str, float | None, str | None]:
    """Validate and normalize a figure width spec into ``(mode, px_value, css_value)``.

    Returns one of:
    * ``("auto", None, None)`` for native SVG width (``None`` or ``"auto"``),
    * ``("full", None, None)`` for 100% of the content box (``"full"``, ``"100%"``, or ``full_width=True``),
    * ``("px", val, None)`` for a positive numeric pixel width, or
    * ``("css", None, css_len)`` for a safe CSS length/percentage (e.g. ``"80%"``, ``"900px"``).
    """
    if not isinstance(full_width, bool):
        raise TypeError("full_width must be a bool")
    if full_width:
        if width is not None and not (isinstance(width, str) and width.strip().lower() in ("full", "100%")):
            raise ValueError("do not pass both width and full_width=True")
        return ("full", None, None)
    if width is None:
        return ("auto", None, None)
    if isinstance(width, bool):
        raise TypeError(f"{param_name} must be 'full', '100%', 'auto', None, a positive number, or a CSS width string")
    if isinstance(width, (int, float)):
        val = float(width)
        if not (val > 0):
            raise ValueError(f"numeric {param_name} must be positive, got {width!r}")
        return ("px", val, None)
    if isinstance(width, str):
        s = width.strip()
        low = s.lower()
        if low == "auto":
            return ("auto", None, None)
        if low in ("full", "100%"):
            return ("full", None, None)
        if low.endswith("px"):
            try:
                px_val = float(low[:-2].strip())
                if px_val <= 0:
                    raise ValueError(f"{param_name} must be positive, got {width!r}")
                return ("px", px_val, None)
            except ValueError as exc:
                if "must be positive" in str(exc):
                    raise
        if not s or any(ch in s for ch in ";{}<>\"'\r\n"):
            raise ValueError(f"invalid {param_name} CSS value {width!r}")
        return ("css", None, s)
    raise TypeError(f"{param_name} must be 'full', '100%', 'auto', None, a positive number, or a CSS width string")


def _normalize_block_align(value: str | None, param_name: str = "align") -> BlockAlign:
    """Validate and normalize a horizontal block alignment (``'left'``, ``'center'`` or ``'right'``)."""
    if not isinstance(value, str):
        raise TypeError(f"{param_name} must be 'left', 'center' or 'right'")
    low = value.strip().lower()
    if low == "centre":
        low = "center"
    if low not in ("left", "center", "right"):
        raise ValueError(f"{param_name} must be 'left', 'center' or 'right', got {value!r}")
    return low  # type: ignore[return-value]


def _normalize_report_max_width(max_width: _ReportMaxWidth) -> str:
    """Validate and normalize ``HtmlReport(..., max_width=...)`` into ``'auto'`` or a CSS ``max-width`` value."""
    if max_width is None:
        return "none"
    if isinstance(max_width, bool):
        raise TypeError("max_width must be 'auto', 'wide', 'full', None, a pixel number, or a CSS length string")
    if isinstance(max_width, (int, float)):
        val = float(max_width)
        if val < 320:
            raise ValueError("numeric max_width must be at least 320 (pixels)")
        return f"{val:g}px"
    if isinstance(max_width, str):
        s = max_width.strip()
        low = s.lower()
        if low == "auto":
            return "auto"
        if low == "wide":
            return "1680px"
        if low in ("full", "none"):
            return "none"
        if not s or any(ch in s for ch in ";{}<>\"'\r\n"):
            raise ValueError(f"invalid max_width CSS value {max_width!r}")
        return s
    raise TypeError("max_width must be 'auto', 'wide', 'full', None, a pixel number, or a CSS length string")


_CSS = """
:root { --sf-font: system-ui, -apple-system, "Segoe UI", Roboto, Helvetica, Arial, sans-serif; --fg:#1f2937; --muted:#6b7280; --line:#e5e7eb; --accent:#2563eb; --bg:#f8fafc; --card:#ffffff; --sf-pad-x: clamp(18px, 3.6vw, 48px); }
* { box-sizing: border-box; }
[hidden] { display: none !important; }
body { margin: 0; font-family: var(--sf-font); color: var(--fg); background: var(--bg); }
.sf-shell { width: 100%; max-width: var(--sf-max-w, 1400px); margin: 0 auto; padding: 0 var(--sf-pad-x); }
header { padding: 24px 0 10px; }
h1 { margin: 0 0 4px; font-size: 1.6rem; font-weight: 650; }
.sf-desc { margin: 4px 0 0; max-width: 100%; color: var(--muted); white-space: pre-line; line-height: 1.5; }
.sf-view > .sf-desc { margin: 2px 0 18px; }
.sf-tabbar { display: flex; align-items: center; gap: 6px; padding: 8px 0 0; border-bottom: 1px solid var(--line); }
.sf-tabs { flex: 1; min-width: 0; display: flex; flex-wrap: nowrap; gap: 4px; overflow-x: auto; scrollbar-width: none; margin-bottom: -1px; }
.sf-tabs::-webkit-scrollbar { display: none; }
.sf-tabs button { flex-shrink: 0; white-space: nowrap; font: inherit; padding: 8px 16px; border: 1px solid transparent; border-bottom-color: var(--line); border-radius: 8px 8px 0 0; background: none; color: var(--muted); cursor: pointer; }
.sf-tabs button:hover { color: var(--fg); }
.sf-tabs button[aria-selected="true"] { color: var(--accent); background: var(--bg); border-color: var(--line); border-bottom-color: var(--bg); font-weight: 600; }
.sf-tab-arrow { flex-shrink: 0; font: inherit; width: 28px; height: 30px; margin-bottom: 4px; border: 1px solid #cbd5e1; border-radius: 6px; background: var(--card); color: var(--fg); cursor: pointer; display: inline-flex; align-items: center; justify-content: center; }
.sf-tab-arrow:hover:not(:disabled) { border-color: #94a3b8; }
.sf-tab-arrow:disabled { color: #cbd5e1; cursor: default; }
.sf-tab-jump { flex-shrink: 0; font: inherit; font-size: .86rem; height: 30px; margin-bottom: 4px; padding: 0 8px; max-width: 14rem; border: 1px solid #cbd5e1; border-radius: 6px; background: var(--card); color: var(--fg); cursor: pointer; }
main { padding: 18px 0 32px; }
.sf-layout { display: flex; align-items: flex-start; gap: 28px; min-width: 0; }
.sf-content { flex: 1; min-width: 0; }
.sf-toc {
  position: sticky; top: 16px; flex: 0 0 236px; width: 236px;
  max-height: calc(100vh - 32px); overflow-y: auto;
  margin: 18px 0 24px 0; padding: 12px 10px 14px;
  background: var(--card); border: 1px solid var(--line); border-radius: 10px;
  font-size: .85rem; line-height: 1.38; scrollbar-width: thin;
}
.sf-toc-hdr { display: flex; align-items: center; justify-content: space-between; gap: 8px; padding: 0 6px 8px; margin-bottom: 6px; border-bottom: 1px solid var(--line); }
.sf-toc-ttl { font-size: .75rem; font-weight: 700; text-transform: uppercase; letter-spacing: .05em; color: var(--muted); }
.sf-toc-close { font: inherit; font-size: .78rem; border: none; background: none; color: var(--muted); cursor: pointer; padding: 2px 5px; border-radius: 4px; line-height: 1; }
.sf-toc-close:hover { color: var(--fg); background: #f1f5f9; }
.sf-toc-open { font: inherit; font-size: .8rem; font-weight: 550; margin: 16px 0 0; padding: 4px 11px; border: 1px solid #cbd5e1; border-radius: 6px; background: var(--card); color: var(--fg); cursor: pointer; }
.sf-toc-open:hover { border-color: #94a3b8; }
.sf-toc-tab { font-size: .73rem; font-weight: 700; text-transform: uppercase; letter-spacing: .04em; color: var(--muted); margin: 10px 6px 4px; }
.sf-toc-tab:first-child { margin-top: 2px; }
.sf-toc-list { display: flex; flex-direction: column; gap: 1px; }
.sf-toc-a {
  display: flex; align-items: baseline; gap: 6px; padding: 5px 8px; border-radius: 6px;
  border-left: 2px solid transparent; color: var(--muted); text-decoration: none;
  transition: background .12s, color .12s, border-color .12s;
}
.sf-toc-a:hover { color: var(--fg); background: #f1f5f9; }
.sf-toc-a.sf-toc-l2 { padding-left: 20px; font-size: .82rem; }
.sf-toc-a.sf-toc-l3 { padding-left: 32px; font-size: .79rem; }
.sf-toc-a.sf-toc-active { color: var(--accent); background: #eff6ff; border-left-color: var(--accent); font-weight: 600; }
.sf-toc-num { color: var(--accent); font-variant-numeric: tabular-nums; flex-shrink: 0; font-size: .8em; font-weight: 600; }
@media (max-width: 900px) {
  .sf-layout { flex-direction: column; align-items: stretch; gap: 0; }
  .sf-toc { position: static; flex: none; width: auto; max-height: 240px; margin: 14px 0 0; }
}
.sf-controls { display: flex; flex-wrap: wrap; gap: 15px 20px; align-items: flex-end; margin-bottom: 16px; }
.sf-control { display: flex; flex-direction: column; gap: 5px; max-width: 100%; }
.sf-control label { font-size: .8rem; font-weight: 600; color: var(--muted); text-transform: uppercase; letter-spacing: .03em; }
.sf-toc-ttl .katex, .sf-toc-tab .katex, .sf-control label .katex { text-transform: none; letter-spacing: normal; }
.sf-picker { display: flex; }
.sf-picker select { font: inherit; padding: 6px 10px; min-width: 9rem; max-width: 22rem; border: 1px solid #cbd5e1; border-radius: 0; background: var(--card); color: var(--fg); }
.sf-picker button { font: inherit; width: 2rem; border: 1px solid #cbd5e1; background: var(--card); color: var(--fg); cursor: pointer; }
.sf-picker button:first-child { border-radius: 6px 0 0 6px; border-right: none; }
.sf-picker button:last-child { border-radius: 0 6px 6px 0; border-left: none; }
.sf-picker button:disabled { color: #cbd5e1; cursor: default; }
.sf-label-row { display: flex; justify-content: space-between; align-items: baseline; gap: 10px; }
.sf-val { font-size: .82rem; font-weight: 650; color: var(--accent); font-variant-numeric: tabular-nums; background: #eff6ff; border: 1px solid #bfdbfe; border-radius: 5px; padding: 0 6px; line-height: 1.35; }
.sf-slider { display: flex; align-items: center; height: 33px; max-width: 100%; background: var(--card); border: 1px solid #cbd5e1; border-radius: 6px; }
.sf-slider input[type="range"] { width: 10.5rem; max-width: calc(100vw - 8rem); margin: 0 9px; accent-color: var(--accent); cursor: pointer; }
.sf-slider input[type="range"]:disabled { cursor: default; opacity: .45; }
.sf-slider button { font: inherit; width: 2rem; height: 100%; border: none; background: transparent; color: var(--fg); cursor: pointer; }
.sf-slider button:first-child { border-right: 1px solid #cbd5e1; border-radius: 5px 0 0 5px; }
.sf-slider button:last-child { border-left: 1px solid #cbd5e1; border-radius: 0 5px 5px 0; }
.sf-slider button:hover:not(:disabled) { background: #f1f5f9; }
.sf-slider button:disabled { color: #cbd5e1; cursor: default; }
.sf-status { color: var(--muted); font-size: .9rem; margin: 0 0 10px; }
.sf-plots { display: grid; gap: 16px; grid-template-columns: repeat(auto-fill, minmax(min(100%, var(--sf-w)), 1fr)); }
.sf-plots.sf-single { grid-template-columns: minmax(0, min(100%, calc(var(--sf-w) + 18px))); }
.sf-plot { position: relative; margin: 0; padding: 8px; background: var(--card); border: 1px solid var(--line); border-radius: 10px; }
.sf-plot > svg, .sf-svg-stage > svg { display: block; width: 100%; height: auto; }
.sf-actions { position: absolute; top: 8px; right: 8px; display: flex; gap: 4px; opacity: 0; transition: opacity .15s; z-index: 2; }
.sf-plot:hover .sf-actions, .sf-actions:focus-within { opacity: 1; }
.sf-act, .sf-plot .sf-dl { font: inherit; font-size: .74rem; padding: 3px 7px; border: 1px solid var(--line); border-radius: 6px; background: rgba(255,255,255,.94); color: var(--muted); cursor: pointer; box-shadow: 0 1px 3px rgba(0,0,0,.06); white-space: nowrap; }
.sf-act:hover, .sf-plot .sf-dl:hover { color: var(--fg); border-color: #cbd5e1; background: #ffffff; }
.sf-empty { color: var(--muted); padding: 40px 0; }
.sf-sec-h1 { margin: 26px 0 10px; padding-bottom: 6px; font-size: 1.32rem; font-weight: 650; border-bottom: 1px solid var(--line); color: var(--fg); }
.sf-sec-h2 { margin: 20px 0 8px; font-size: 1.12rem; font-weight: 630; color: var(--fg); }
.sf-sec-h3 { margin: 16px 0 6px; font-size: .98rem; font-weight: 620; color: var(--fg); }
.sf-view > .sf-sec-h1:first-child, .sf-view > .sf-sec-h2:first-child { margin-top: 4px; }
.sf-sec-num { color: var(--accent); margin-right: .45em; font-variant-numeric: tabular-nums; }
.sf-prose { width: 100%; max-width: 100%; line-height: 1.64; margin: 10px 0 14px; color: var(--fg); }
.sf-prose p { margin: 0 0 10px; max-width: 100%; white-space: pre-line; }
.sf-prose p:last-child { margin: 0; }
.sf-math-disp { display: block; text-align: center; margin: .65em 0; overflow-x: auto; overflow-y: hidden; }
.sf-eq-block { width: 100%; max-width: 100%; margin: 16px 0 20px; padding: 12px 18px; background: var(--card); border: 1px solid var(--line); border-radius: 10px; }
.sf-eq-row { display: flex; align-items: center; justify-content: space-between; gap: 16px; }
.sf-eq-body { flex: 1; min-width: 0; text-align: center; overflow-x: auto; overflow-y: hidden; display: flex; flex-direction: column; gap: 8px; }
.sf-eq-body .katex-display { margin: .25em 0; }
.sf-eq-num { flex: 0 0 auto; font-weight: 600; color: var(--muted); font-variant-numeric: tabular-nums; user-select: none; }
.sf-eq-cap { margin: 8px 4px 0; font-size: .86rem; line-height: 1.45; color: var(--muted); text-align: center; }
.sf-kpis {
  display: grid; gap: 14px; margin: 14px 0 20px;
  grid-template-columns: repeat(var(--sf-kpi-cols, auto-fit), minmax(0, 1fr));
}
.sf-kpi {
  background: var(--card); border: 1px solid var(--line);
  border-top: 3px solid var(--sf-kpi-accent, var(--accent));
  border-radius: 10px; padding: 14px 18px;
  box-shadow: 0 1px 2px rgba(15, 23, 42, .04);
  display: flex; flex-direction: column; justify-content: flex-start; min-width: 0;
}
.sf-kpi-val {
  font-size: 1.52rem; font-weight: 700; line-height: 1.18; color: var(--fg);
  font-variant-numeric: tabular-nums; word-break: break-word;
}
.sf-kpi-lbl {
  margin-top: 5px; font-size: .78rem; font-weight: 650; color: var(--muted);
  text-transform: uppercase; letter-spacing: .035em; line-height: 1.3;
}
.sf-kpi-sub {
  margin-top: 4px; font-size: .78rem; line-height: 1.32;
  color: var(--sf-kpi-sub, var(--muted)); font-variant-numeric: tabular-nums;
}
@media (max-width: 960px) {
  .sf-kpis:not([data-sf-kcols]) { grid-template-columns: repeat(auto-fit, minmax(175px, 1fr)) !important; }
}
@media (max-width: 640px) {
  .sf-kpis { grid-template-columns: repeat(auto-fit, minmax(140px, 1fr)) !important; }
}
.sf-ref { color: var(--accent); text-decoration: none; font-weight: 550; border-bottom: 1px solid rgba(37,99,235,.35); }
.sf-ref:hover { border-bottom-color: var(--accent); }
.sf-cite-grp { white-space: nowrap; font-variant-numeric: tabular-nums; }
svg .sf-cite { cursor: pointer; fill: var(--accent); text-decoration: underline; text-decoration-thickness: 1px; text-underline-offset: 2px; }
.sf-bib { list-style: none; margin: 12px 0 22px; padding: 0; width: 100%; max-width: 100%; display: flex; flex-direction: column; gap: 10px; }
.sf-bib-item { display: flex; align-items: baseline; gap: 12px; padding: 4px 8px; margin: 0 -8px; border-radius: 6px; line-height: 1.55; color: var(--fg); }
.sf-bib-num { flex: 0 0 auto; min-width: 2.3rem; text-align: right; font-weight: 650; color: var(--accent); font-variant-numeric: tabular-nums; user-select: none; }
.sf-bib-body { flex: 1; min-width: 0; max-width: 100%; word-break: break-word; }
.sf-bib-url { display: inline-flex; align-items: center; gap: 3px; margin-left: 8px; font-size: .86em; color: var(--accent); text-decoration: none; border-bottom: 1px solid rgba(37,99,235,.32); word-break: break-all; }
.sf-bib-url:hover { border-bottom-color: var(--accent); }
.sf-doc-fig { width: min(100%, calc(var(--sf-w, 640px) + 18px)); max-width: 100%; margin: 14px auto 18px 0; }
.sf-doc-fig.sf-fig-full { width: 100%; }
.sf-doc-fig.sf-align-center { margin-left: auto; margin-right: auto; }
.sf-doc-fig.sf-align-right { margin-left: auto; margin-right: 0; }
.sf-svg-stage { position: relative; }
.sf-fig-cap, .sf-tbl-cap { margin: 8px 4px 2px; font-size: .88rem; line-height: 1.45; color: var(--muted); text-align: center; }
.sf-tbl-cap { margin: 0 4px 6px; text-align: left; }
.sf-table-block .sf-tbl-cap:last-child { margin: 8px 4px 0; }
.sf-cap-num { color: var(--fg); font-weight: 650; }
.sf-df-block { --sf-df-w: 640px; margin: 14px 0 20px; }
.sf-df-block.sf-fig-full > .sf-plots.sf-single { grid-template-columns: minmax(0, 1fr); }
.sf-df-block.sf-fig-full > .sf-fig-cap { max-width: 100%; }
.sf-df-block.sf-align-center > .sf-controls { justify-content: center; }
.sf-df-block.sf-align-right > .sf-controls { justify-content: flex-end; }
.sf-df-block.sf-align-center > .sf-status { text-align: center; }
.sf-df-block.sf-align-right > .sf-status { text-align: right; }
.sf-df-block.sf-align-center > .sf-plots.sf-single { justify-content: center; }
.sf-df-block.sf-align-right > .sf-plots.sf-single { justify-content: end; }
.sf-df-block > .sf-fig-cap { max-width: min(100%, calc(var(--sf-df-w, 640px) + 18px)); }
.sf-df-block.sf-align-center > .sf-fig-cap { margin-left: auto; margin-right: auto; }
.sf-df-block.sf-align-right > .sf-fig-cap { margin-left: auto; margin-right: 0; }
.sf-table-block { margin: 14px 0 20px; width: fit-content; max-width: 100%; display: flex; flex-direction: column; }
.sf-table-block.sf-align-center { margin-left: auto; margin-right: auto; align-items: center; }
.sf-table-block.sf-align-center > .sf-tbl-cap { text-align: center; }
.sf-table-block.sf-align-right { margin-left: auto; margin-right: 0; align-items: flex-end; }
.sf-table-block.sf-align-right > .sf-tbl-cap { text-align: right; }
.sf-table-block > .sf-tbl-cap { width: 0; min-width: 100%; }
.sf-tbl-box { position: relative; display: inline-flex; flex-direction: column; max-width: 100%; }
.sf-tbl-tools { display: flex; align-items: center; justify-content: flex-end; gap: 8px; margin-bottom: 5px; min-height: 25px; }
.sf-tbl-tools-open { justify-content: space-between; }
.sf-tbl-tools:not(.sf-tbl-tools-open) { position: absolute; top: -13px; right: 6px; margin: 0; min-height: 0; z-index: 3; pointer-events: none; }
.sf-tbl-tools:not(.sf-tbl-tools-open) .sf-tbl-acts { opacity: 0; pointer-events: auto; background: rgba(255,255,255,.96); padding: 2px; border-radius: 7px; box-shadow: 0 2px 6px rgba(15,23,42,.08); transition: opacity .15s; }
.sf-table-block:hover .sf-tbl-acts, .sf-tbl-tools:focus-within .sf-tbl-acts { opacity: 1; }
.sf-tbl-acts { display: inline-flex; gap: 4px; margin-left: auto; }
.sf-tbl-search { font: inherit; font-size: .82rem; padding: 3px 9px; width: 12.5rem; max-width: 55vw; border: 1px solid #cbd5e1; border-radius: 6px; background: var(--card); color: var(--fg); }
.sf-tbl-search:focus { outline: none; border-color: var(--accent); box-shadow: 0 0 0 2px rgba(37,99,235,.15); }
.sf-tbl-count { font-size: .76rem; color: var(--muted); font-variant-numeric: tabular-nums; white-space: nowrap; }
.sf-table-wrap { display: inline-block; max-width: 100%; overflow-x: auto; background: var(--sf-tr-bg, #ffffff); }
.sf-table { border-collapse: separate; border-spacing: 0; font-family: var(--sf-tfont, inherit); font-size: var(--sf-tf-size, 14px); line-height: var(--sf-tlh, 1.25); color: var(--sf-tr-fg, var(--fg)); font-variant-numeric: tabular-nums; min-width: 240px; }
.sf-table thead th { position: sticky; top: 0; z-index: 2; background: var(--sf-th-bg, #f1f5f9); color: var(--sf-th-fg, #0f172a); font-size: var(--sf-th-size, 14px); font-weight: var(--sf-th-wt, 700); padding: var(--sf-tpad-y, 7px) var(--sf-tpad-x, 12px); white-space: nowrap; user-select: none; }
.sf-table[data-sf-sortable="1"] thead th { cursor: pointer; }
.sf-table[data-sf-sortable="1"] thead th:hover { filter: brightness(0.97); }
.sf-table[data-sf-sortable="1"] thead th[aria-sort="ascending"]::after { content: " \25b2"; font-size: .72em; opacity: .75; }
.sf-table[data-sf-sortable="1"] thead th[aria-sort="descending"]::after { content: " \25bc"; font-size: .72em; opacity: .75; }
.sf-table tbody tr { background: var(--sf-tr-bg, #ffffff); }
.sf-table tbody tr:nth-child(even) { background: var(--sf-tr-alt, #f8fafc); }
.sf-table tbody td { padding: var(--sf-tpad-y, 7px) var(--sf-tpad-x, 12px); white-space: pre-line; }
@keyframes sfRefPulse { 0% { box-shadow: 0 0 0 3px rgba(37,99,235,.45); } 100% { box-shadow: 0 0 0 0 rgba(37,99,235,0); } }
.sf-ref-flash { border-radius: 8px; animation: sfRefPulse 1.3s ease-out; }
footer { padding: 0 0 24px; color: var(--muted); font-size: .75rem; }
"""

_JS = r"""
(function () {
  "use strict";
  var SF = window.__sf;
  var DATA = SF.data;
  var main = document.getElementById("sf-main");
  var tabbar = document.getElementById("sf-tabbar");
  var nav = document.getElementById("sf-tabs");
  var tabLeft = document.getElementById("sf-tab-left");
  var tabRight = document.getElementById("sf-tab-right");
  var tabJump = document.getElementById("sf-tab-jump");
  var tocAside = document.getElementById("sf-toc");
  var tocTitleEl = document.getElementById("sf-toc-ttl");
  var tocList = document.getElementById("sf-toc-list");
  var tocClose = document.getElementById("sf-toc-close");
  var tocOpen = document.getElementById("sf-toc-open");
  var views = [], tabButtons = [], active = 0, hashTimer = null;
  var tocCollapsed = false, tocLinks = [], spyRaf = 0;
  if (tocTitleEl && DATA.tocTitle) SF.setRichText(tocTitleEl, DATA.tocTitle);
  if (tocOpen && DATA.tocTitle) SF.setRichText(tocOpen, "\u2630 " + DATA.tocTitle);

  function el(tag, cls, text) {
    var e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text !== undefined) e.textContent = text;
    return e;
  }
  function prefixMatches(panel, sel, depth) {
    for (var i = 0; i < depth; i++) if (panel.k[i] !== sel[i]) return false;
    return true;
  }
  function optionsAt(tab, sel, level) {
    var seen = new Set(), out = [];
    tab.panels.forEach(function (p) {
      if (prefixMatches(p, sel, level) && !seen.has(p.k[level])) { seen.add(p.k[level]); out.push(p.k[level]); }
    });
    return out;
  }
  function panelBaseName(tab, panel) {
    return [tab.name].concat(panel.k).join("_").replace(/[^\w.-]+/g, "_").replace(/^_+|_+$/g, "") || "plot";
  }
  function panelTitle(tab, panel) {
    return panel.k.length ? (tab.name + " \u00b7 " + panel.k.join(" \u00b7 ")) : tab.name;
  }

  function pickFallback(opts, prev) {
    if (!opts.length) return undefined;
    if (prev !== undefined && prev !== null) {
      var target = Number(prev);
      if (!isNaN(target)) {
        var best = opts[0], bestDist = Infinity;
        for (var i = 0; i < opts.length; i++) {
          var v = Number(opts[i]);
          if (!isNaN(v) && Math.abs(v - target) < bestDist) { bestDist = Math.abs(v - target); best = opts[i]; }
        }
        if (bestDist < Infinity) return best;
      }
    }
    return opts[0];
  }

  function attachPlotActions(fig, svgHost, svg, ttl, base) {
    var bar = el("div", "sf-actions");
    var exp = el("button", "sf-act", "\u2922"); exp.type = "button"; exp.title = "Expand & zoom (or double-click plot)";
    exp.addEventListener("click", function () { SF.openLightbox(svg, ttl, null, base); });
    var cpPng = el("button", "sf-act", "\u29c9 PNG"); cpPng.type = "button"; cpPng.title = "Copy plot as high-DPI PNG";
    cpPng.addEventListener("click", function () { SF.copyPng(svg, base, cpPng); });
    var dlPng = el("button", "sf-act", "\u2913 PNG"); dlPng.type = "button"; dlPng.title = "Download plot as PNG";
    dlPng.addEventListener("click", function () { SF.downloadPng(svg, base, dlPng); });
    var dl = el("button", "sf-act sf-dl", "\u2913 SVG"); dl.type = "button"; dl.title = "Download plot as SVG";
    dl.addEventListener("click", function () { SF.downloadSvg(svg, base); });
    bar.append(exp, cpPng, dlPng, dl);
    svgHost.appendChild(bar);
    svgHost.addEventListener("dblclick", function (e) {
      if (e.target && e.target.closest && (e.target.closest(".sf-actions") || e.target.closest(".sf-leg-hit"))) return;
      var svgEl = svgHost.querySelector("svg");
      var focus = svgEl ? SF.focusBoxFromEvent(svgEl, e) : null;
      SF.openLightbox(svg, ttl, focus, base);
    });
  }

  function mountExplorer(host, spec, idPrefix, syncUrl) {
    var controls = el("div", "sf-controls"), widgets = [];
    var sliderSet = new Set(spec.sliders || []);
    var explorer = { tab: spec, widgets: widgets, status: null, plots: null, sel: [], syncUrl: syncUrl };
    (spec.keys || []).slice(0, spec.dropdowns || 0).forEach(function (key, level) {
      var isSlider = sliderSet.has(key);
      var dispKey = (spec.keyLabels && spec.keyLabels[level]) || key;
      var plainKey = (spec.keyPlainLabels && spec.keyPlainLabels[level]) || dispKey;
      var box = el("div", isSlider ? "sf-control sf-control-slider" : "sf-control"), id = idPrefix + "-" + level;
      var label = el("label"); label.htmlFor = id; SF.setRichText(label, dispKey);
      var prev = el("button", null, "\u2039"), next = el("button", null, "\u203a");
      prev.type = next.type = "button"; prev.title = "Previous " + plainKey; next.title = "Next " + plainKey;

      if (isSlider) {
        var topRow = el("div", "sf-label-row"), valOut = el("output", "sf-val", "");
        valOut.htmlFor = id;
        topRow.append(label, valOut);
        var wrap = el("div", "sf-slider"), range = el("input");
        range.type = "range"; range.id = id; range.min = "0"; range.max = "0"; range.step = "1"; range.value = "0";
        var w = { kind: "slider", input: range, val: valOut, prev: prev, next: next, opts: [] };
        range.addEventListener("input", function () {
          var idx = parseInt(range.value, 10) || 0;
          if (w.opts[idx] !== undefined) { explorer.sel[level] = w.opts[idx]; refresh(explorer, level + 1, true); }
        });
        range.addEventListener("change", function () { if (explorer.syncUrl) flushHash(); });
        [[prev, -1], [next, 1]].forEach(function (pair) {
          pair[0].addEventListener("click", function () {
            var i = (parseInt(range.value, 10) || 0) + pair[1];
            if (i >= 0 && i < w.opts.length) {
              range.value = String(i); explorer.sel[level] = w.opts[i]; refresh(explorer, level + 1, false);
            }
          });
        });
        wrap.append(prev, range, next); box.append(topRow, wrap); controls.appendChild(box);
        widgets.push(w);
      } else {
        var picker = el("div", "sf-picker"), select = el("select");
        select.id = id;
        var wSel = { kind: "select", input: select, prev: prev, next: next, opts: [] };
        select.addEventListener("change", function () { explorer.sel[level] = select.value; refresh(explorer, level + 1, false); });
        [[prev, -1], [next, 1]].forEach(function (pair) {
          pair[0].addEventListener("click", function () {
            var i = select.selectedIndex + pair[1];
            if (i >= 0 && i < select.options.length) { select.selectedIndex = i; select.dispatchEvent(new Event("change")); }
          });
        });
        picker.append(prev, select, next); box.append(label, picker); controls.appendChild(box);
        widgets.push(wSel);
      }
    });
    if (widgets.length) host.appendChild(controls);
    var status = el("p", "sf-status"), plots = el("div", "sf-plots");
    var plotWStr = (spec.plotWidth || 640) + "px";
    plots.style.setProperty("--sf-w", plotWStr);
    host.style.setProperty("--sf-df-w", plotWStr);
    if (spec.columns) plots.style.gridTemplateColumns = "repeat(" + spec.columns + ", minmax(0, 1fr))";
    host.append(status, plots);
    if (spec.caption_html) {
      var cap = el("p", "sf-fig-cap");
      cap.innerHTML = spec.caption_html;
      host.appendChild(cap);
    }
    explorer.status = status;
    explorer.plots = plots;
    return explorer;
  }

  function buildView(tab, index) {
    var section = el("section", "sf-view");
    section.id = "sf-view-" + index;
    section.setAttribute("role", "tabpanel");
    if (tab.description_html) {
      var descP = el("p", "sf-desc");
      descP.innerHTML = tab.description_html;
      section.appendChild(descP);
    } else if (tab.description) {
      section.appendChild(el("p", "sf-desc", tab.description));
    }
    var primary = null, Hydrators = [];
    if (tab.panels && tab.panels.length) {
      var primaryHost = section;
      var tAlignCls = (tab.align === "center" || tab.align === "right") ? (" sf-align-" + tab.align) : "";
      if (tab.id || tab.caption_html || tAlignCls) {
        primaryHost = el("div", "sf-df-block" + tAlignCls);
        if (tab.id) primaryHost.id = tab.id;
        section.appendChild(primaryHost);
      }
      primary = mountExplorer(primaryHost, tab, "sf-" + index, true);
      Hydrators.push(function () { refresh(primary, 0, false); });
    }
    (tab.blocks || []).forEach(function (blk, bIdx) {
      if (blk.type === "section") {
        var tag = blk.level === 1 ? "h2" : (blk.level === 2 ? "h3" : "h4");
        var h = el(tag, "sf-sec-h" + blk.level);
        if (blk.id) h.id = blk.id;
        if (blk.num) h.appendChild(el("span", "sf-sec-num", blk.num));
        var span = document.createElement("span");
        span.innerHTML = blk.title_html;
        h.appendChild(span);
        section.appendChild(h);
      } else if (blk.type === "text") {
        var div = el("div", "sf-prose");
        div.innerHTML = blk.html;
        section.appendChild(div);
      } else if (blk.type === "kpis") {
        var kpiHolder = document.createElement("div");
        kpiHolder.innerHTML = blk.html;
        if (kpiHolder.firstElementChild) section.appendChild(kpiHolder.firstElementChild);
      } else if (blk.type === "equation") {
        var eqHolder = document.createElement("div");
        eqHolder.innerHTML = blk.html;
        if (eqHolder.firstElementChild) section.appendChild(eqHolder.firstElementChild);
      } else if (blk.type === "references") {
        var bibHolder = document.createElement("div");
        bibHolder.innerHTML = blk.html;
        if (bibHolder.firstElementChild) section.appendChild(bibHolder.firstElementChild);
      } else if (blk.type === "html_table") {
        var holder = document.createElement("div");
        section.appendChild(holder);
        Hydrators.push(function () {
          SF.withSvgs([blk], function (chunks) {
            holder.innerHTML = chunks[0];
            var tblRoot = holder.firstElementChild;
            if (tblRoot) {
              holder.replaceWith(tblRoot);
              SF.renderMath(tblRoot);
            }
          });
        });
      } else if (blk.type === "svg") {
        var fAlignCls = (blk.align === "center" || blk.align === "right") ? (" sf-align-" + blk.align) : "";
        var fFullCls = blk.full_width ? " sf-fig-full" : "";
        var fig = el("figure", "sf-plot sf-doc-fig" + fFullCls + fAlignCls);
        if (blk.id) fig.id = blk.id;
        if (blk.css_width) fig.style.width = "min(100%, " + blk.css_width + ")";
        else if (!blk.full_width && blk.width) fig.style.setProperty("--sf-w", blk.width + "px");
        var stage = el("div", "sf-svg-stage");
        fig.appendChild(stage);
        if (blk.caption_html) {
          var fc = el("figcaption", "sf-fig-cap");
          fc.innerHTML = blk.caption_html;
          fig.appendChild(fc);
        }
        section.appendChild(fig);
        Hydrators.push(function () {
          SF.withSvgs([blk], function (svgs) {
            var svg = svgs[0];
            stage.innerHTML = svg;
            SF.renderMath(stage);
            var base = (blk.base || "figure").replace(/[^\w.-]+/g, "_") || "figure";
            attachPlotActions(fig, stage, svg, blk.title || DATA.title, base);
          }, function (err) {
            stage.textContent = "Could not load figure: " + (err && err.message || err);
          });
        });
      } else if (blk.type === "df_plots") {
        var dAlignCls = (blk.align === "center" || blk.align === "right") ? (" sf-align-" + blk.align) : "";
        var dFullCls = blk.full_width ? " sf-fig-full" : "";
        var wrap = el("div", "sf-df-block" + dFullCls + dAlignCls);
        if (blk.id) wrap.id = blk.id;
        if (blk.css_width) wrap.style.width = "min(100%, " + blk.css_width + ")";
        section.appendChild(wrap);
        var subExp = mountExplorer(wrap, blk, "sf-" + index + "-b" + bIdx, false);
        Hydrators.push(function () { refresh(subExp, 0, false); });
      }
    });
    main.appendChild(section);
    return {
      tab: tab,
      section: section,
      widgets: primary ? primary.widgets : [],
      status: primary ? primary.status : null,
      plots: primary ? primary.plots : null,
      sel: primary ? primary.sel : [],
      primary: primary,
      hydrators: Hydrators,
      ready: false
    };
  }

  function refresh(view, fromLevel, deferHash) {
    var tab = view.tab, m = tab.dropdowns || 0;
    for (var i = fromLevel; i < m; i++) {
      var opts = optionsAt(tab, view.sel, i), w = view.widgets[i];
      w.opts = opts;
      if (opts.indexOf(view.sel[i]) < 0) {
        view.sel[i] = w.kind === "slider" ? pickFallback(opts, view.sel[i]) : opts[0];
      }
      if (w.kind === "slider") {
        var idx = Math.max(0, opts.indexOf(view.sel[i]));
        w.input.max = String(Math.max(0, opts.length - 1));
        w.input.value = String(idx);
        w.input.disabled = opts.length <= 1;
        SF.setRichText(w.val, opts.length ? view.sel[i] : "");
        w.input.title = opts.length > 1 ? (opts[0] + " \u2026 " + opts[opts.length - 1] + " (" + opts.length + " values)") : (opts[0] || "");
      } else {
        w.input.replaceChildren.apply(w.input, opts.map(function (o) { return new Option(o, o); }));
        w.input.value = view.sel[i];
      }
    }
    view.sel.length = m;
    view.widgets.forEach(function (w, idx) {
      if (w.kind === "slider") SF.setRichText(w.val, w.opts.length ? view.sel[idx] : "");
      var curIdx = w.kind === "slider" ? (parseInt(w.input.value, 10) || 0) : w.input.selectedIndex;
      w.prev.disabled = curIdx <= 0;
      w.next.disabled = curIdx >= w.opts.length - 1;
    });
    var shown = (tab.panels || []).filter(function (p) { return prefixMatches(p, view.sel, m); });
    var token = view.token = (view.token || 0) + 1;
    SF.withSvgs(shown, function (svgs) {
      if (view.token === token) renderPlots(view, shown, svgs);
    }, function (err) {
      if (view.token !== token) return;
      view.plots.replaceChildren(el("p", "sf-empty", "Could not load plots: " + (err && err.message || err)));
    });
    view.status.textContent = m < (tab.keys || []).length ? shown.length + (shown.length === 1 ? " plot" : " plots") : "";
    view.status.hidden = !view.status.textContent;
    if (view.syncUrl !== false) {
      if (deferHash) {
        clearTimeout(hashTimer);
        hashTimer = setTimeout(writeHash, 120);
      } else {
        flushHash();
      }
    }
  }

  function renderPlots(view, shown, svgs) {
    var tab = view.tab;
    view.plots.replaceChildren();
    view.plots.classList.toggle("sf-single", shown.length === 1 && !tab.columns);
    shown.forEach(function (p, idx) {
      var svg = svgs[idx];
      var fig = el("figure", "sf-plot");
      fig.innerHTML = svg;
      SF.renderMath(fig);
      var base = panelBaseName(tab, p), ttl = panelTitle(tab, p);
      attachPlotActions(fig, fig, svg, ttl, base);
      view.plots.appendChild(fig);
    });
    if (!shown.length) view.plots.appendChild(el("p", "sf-empty", "No plots for this selection."));
  }

  function flushHash() {
    clearTimeout(hashTimer);
    writeHash();
  }

  function writeHash() {
    var view = views[active]; if (!view) return;
    var params = new URLSearchParams();
    if (DATA.tabs.length > 1) params.set("tab", view.tab.name);
    (view.tab.keys || []).slice(0, view.tab.dropdowns || 0).forEach(function (k, i) {
      if (view.sel[i] !== undefined) params.set(k, view.sel[i]);
    });
    var hash = params.toString();
    try { history.replaceState(null, "", hash ? "#" + hash : location.pathname + location.search); }
    catch (e) { /* some browsers restrict history on file:// pages */ }
  }

  function syncTabOverflow() {
    if (!tabbar || tabbar.hidden) return;
    var over = nav.scrollWidth > nav.clientWidth + 2;
    tabLeft.hidden = tabRight.hidden = !over;
    tabJump.hidden = !over && DATA.tabs.length <= 6;
    if (over) {
      tabLeft.disabled = nav.scrollLeft <= 1;
      tabRight.disabled = nav.scrollLeft + nav.clientWidth >= nav.scrollWidth - 2;
    }
  }

  function tabSections(tab, tIdx) {
    var out = [];
    (tab.blocks || []).forEach(function (blk) {
      if (blk.type === "section" && !blk.no_toc) {
        out.push({ id: blk.id, level: blk.level || 1, num: blk.num || "", title: blk.title || "", toc_html: blk.toc_html || "", tab: tIdx });
      }
    });
    return out;
  }

  function syncToc() {
    if (!tocAside || !tocList) return;
    var mode = DATA.toc;
    if (mode === false) {
      tocAside.hidden = true;
      if (tocOpen) tocOpen.hidden = true;
      tocLinks = [];
      return;
    }
    var groups = [];
    if (mode === true && DATA.tabs.length > 1) {
      DATA.tabs.forEach(function (t, ti) {
        var secs = tabSections(t, ti);
        if (secs.length) groups.push({ tabName: t.name, tabIdx: ti, secs: secs });
      });
    } else if (DATA.tabs[active]) {
      var curSecs = tabSections(DATA.tabs[active], active);
      if (curSecs.length) groups.push({ tabName: null, tabIdx: active, secs: curSecs });
    }
    if (!groups.length) {
      tocAside.hidden = true;
      if (tocOpen) tocOpen.hidden = true;
      tocLinks = [];
      return;
    }
    tocList.replaceChildren();
    tocLinks = [];
    var showTabHdr = groups.length > 1;
    groups.forEach(function (g) {
      if (showTabHdr && g.tabName) {
        var tHdr = el("div", "sf-toc-tab");
        SF.setRichText(tHdr, g.tabName);
        tocList.appendChild(tHdr);
      }
      g.secs.forEach(function (s) {
        var a = el("a", "sf-toc-a sf-toc-l" + s.level);
        a.href = "#" + s.id;
        a.setAttribute("data-sf-tab", String(g.tabIdx));
        if (s.num) a.appendChild(el("span", "sf-toc-num", s.num));
        var tSpan = document.createElement("span");
        if (s.toc_html) tSpan.innerHTML = s.toc_html;
        else tSpan.textContent = s.title;
        a.appendChild(tSpan);
        a.addEventListener("click", function (e) {
          e.preventDefault();
          if (g.tabIdx !== active) activate(g.tabIdx);
          var dest = document.getElementById(s.id);
          if (dest && dest.scrollIntoView) dest.scrollIntoView({ behavior: "smooth", block: "start" });
          setActiveTocId(s.id);
        });
        tocList.appendChild(a);
        tocLinks.push({ id: s.id, tab: g.tabIdx, el: a });
      });
    });
    SF.renderMath(tocList);
    tocAside.hidden = tocCollapsed;
    if (tocOpen) tocOpen.hidden = !tocCollapsed;
    updateScrollSpy();
  }

  function setActiveTocId(secId) {
    tocLinks.forEach(function (item) {
      var on = item.id === secId;
      item.el.classList.toggle("sf-toc-active", on);
    });
  }

  function updateScrollSpy() {
    if (!tocLinks.length || tocCollapsed) return;
    var activeLinks = tocLinks.filter(function (it) { return it.tab === active; });
    if (!activeLinks.length) { setActiveTocId(null); return; }
    var chosen = activeLinks[0].id;
    for (var i = 0; i < activeLinks.length; i++) {
      var hEl = document.getElementById(activeLinks[i].id);
      if (hEl && hEl.getBoundingClientRect().top <= 120) {
        chosen = activeLinks[i].id;
      }
    }
    setActiveTocId(chosen);
  }

  if (tocClose) {
    tocClose.addEventListener("click", function () {
      tocCollapsed = true;
      if (tocAside) tocAside.hidden = true;
      if (tocOpen) tocOpen.hidden = false;
    });
  }
  if (tocOpen) {
    tocOpen.addEventListener("click", function () {
      tocCollapsed = false;
      if (tocAside) tocAside.hidden = false;
      tocOpen.hidden = true;
      updateScrollSpy();
    });
  }
  window.addEventListener("scroll", function () {
    if (spyRaf) return;
    spyRaf = requestAnimationFrame(function () { spyRaf = 0; updateScrollSpy(); });
  }, { passive: true });

  function activate(index) {
    active = index;
    views.forEach(function (v, i) { v.section.hidden = i !== index; });
    tabButtons.forEach(function (b, i) { b.setAttribute("aria-selected", String(i === index)); b.tabIndex = i === index ? 0 : -1; });
    if (tabJump) tabJump.value = String(index);
    var view = views[index];
    if (!view.ready) {
      view.ready = true;
      SF.renderMath(view.section);
      view.hydrators.forEach(function (fn) { fn(); });
      if (!view.primary) writeHash();
    } else {
      writeHash();
    }
    syncToc();
    syncTabOverflow();
    if (tabButtons[index] && tabButtons[index].scrollIntoView) {
      tabButtons[index].scrollIntoView({ block: "nearest", inline: "center" });
    }
    syncTabOverflow();
  }

  DATA.tabs.forEach(function (tab, i) { views.push(buildView(tab, i)); });
  if (DATA.tabs.length > 1) {
    tabbar.hidden = false;
    DATA.tabs.forEach(function (tab, i) {
      var b = el("button");
      SF.setRichText(b, tab.name);
      b.type = "button"; b.setAttribute("role", "tab"); b.setAttribute("aria-controls", "sf-view-" + i);
      b.addEventListener("click", function () { activate(i); });
      b.addEventListener("keydown", function (e) {
        var d = e.key === "ArrowRight" ? 1 : e.key === "ArrowLeft" ? -1 : 0;
        if (d) { var j = (i + d + tabButtons.length) % tabButtons.length; activate(j); tabButtons[j].focus(); }
      });
      tabButtons.push(b); nav.appendChild(b);
      tabJump.appendChild(new Option((i + 1) + ". " + (tab.plain_name || tab.name), String(i)));
    });
    [[tabLeft, -1], [tabRight, 1]].forEach(function (pair) {
      pair[0].addEventListener("click", function () {
        nav.scrollBy({ left: pair[1] * Math.max(180, nav.clientWidth * 0.6), behavior: "smooth" });
      });
    });
    nav.addEventListener("scroll", syncTabOverflow, { passive: true });
    nav.addEventListener("wheel", function (e) {
      if (nav.scrollWidth > nav.clientWidth + 2 && Math.abs(e.deltaY) > Math.abs(e.deltaX)) {
        e.preventDefault(); nav.scrollLeft += e.deltaY;
      }
    }, { passive: false });
    tabJump.addEventListener("change", function () { activate(parseInt(tabJump.value, 10) || 0); tabJump.blur(); });
    window.addEventListener("resize", syncTabOverflow);
  }

  // Restore a shared selection from the URL fragment (#tab=..&key=value..).
  var hdrEl = document.querySelector("header");
  if (hdrEl) SF.renderMath(hdrEl);
  var ftrEl = document.querySelector("footer");
  if (ftrEl) SF.renderMath(ftrEl);
  var params = new URLSearchParams(location.hash.slice(1)), start = 0;
  DATA.tabs.forEach(function (tab, i) { if (tab.name === params.get("tab")) start = i; });
  var startView = views[start];
  if (startView) {
    if (startView.primary) {
      var restored = (startView.tab.keys || []).slice(0, startView.tab.dropdowns || 0).map(function (k) { return params.get(k); });
      startView.primary.sel = startView.sel = restored;
    }
    activate(start);
  }

  function extractTableRows(tbl, sep, csvQuote) {
    var lines = [];
    function cellText(c) {
      if (!c.querySelector || !c.querySelector(".katex-mathml")) return c.textContent || "";
      var clone = c.cloneNode(true);
      var mml = clone.querySelectorAll(".katex-mathml");
      for (var i = 0; i < mml.length; i++) mml[i].remove();
      return clone.textContent || "";
    }
    function fmtRow(tr) {
      return Array.prototype.map.call(tr.cells, function (c) {
        var s = cellText(c).replace(/\r?\n/g, " ").trim();
        if (csvQuote && (s.indexOf(",") >= 0 || s.indexOf('"') >= 0 || s.indexOf("\n") >= 0)) {
          return '"' + s.replace(/"/g, '""') + '"';
        }
        return csvQuote ? s : s.replace(/\t/g, " ");
      }).join(sep);
    }
    if (tbl.tHead && tbl.tHead.rows.length) lines.push(fmtRow(tbl.tHead.rows[0]));
    var tb = tbl.tBodies[0];
    if (tb) {
      Array.prototype.forEach.call(tb.rows, function (r) { if (!r.hidden) lines.push(fmtRow(r)); });
    }
    return lines.join("\r\n");
  }

  function flashBtn(btn, msg) {
    var orig = btn._orig || (btn._orig = btn.textContent);
    btn.textContent = msg;
    clearTimeout(btn._tm);
    btn._tm = setTimeout(function () { btn.textContent = orig; }, 1200);
  }

  main.addEventListener("input", function (e) {
    var inp = e.target;
    if (!inp || !inp.classList || !inp.classList.contains("sf-tbl-search")) return;
    var block = inp.closest(".sf-table-block"), tbl = block && block.querySelector("table.sf-table");
    var tb = tbl && tbl.tBodies[0];
    if (!tb) return;
    var q = (inp.value || "").trim().toLowerCase(), shown = 0, tot = tb.rows.length;
    Array.prototype.forEach.call(tb.rows, function (r) {
      var match = !q || (r.textContent || "").toLowerCase().indexOf(q) >= 0;
      r.hidden = !match;
      if (match) shown++;
    });
    var badge = block.querySelector(".sf-tbl-count");
    if (badge) badge.textContent = q ? (shown + " / " + tot + " rows") : (tot + " rows");
  });

  // Clickable cross-references (<a class="sf-ref" href="#sf-..." data-sf-tab="i">),
  // table copy/CSV export buttons, and click-to-sort HTML table headers.
  main.addEventListener("click", function (e) {
    var copyBtn = e.target && e.target.closest && e.target.closest("button.sf-tbl-copy");
    if (copyBtn) {
      var blkC = copyBtn.closest(".sf-table-block"), tblC = blkC && blkC.querySelector("table.sf-table");
      if (tblC && navigator.clipboard && navigator.clipboard.writeText) {
        navigator.clipboard.writeText(extractTableRows(tblC, "\t", false)).then(function () {
          flashBtn(copyBtn, "\u2713 Copied");
        });
      }
      return;
    }
    var csvBtn = e.target && e.target.closest && e.target.closest("button.sf-tbl-csv");
    if (csvBtn) {
      var blkD = csvBtn.closest(".sf-table-block"), tblD = blkD && blkD.querySelector("table.sf-table");
      if (tblD) {
        var name = ((blkD.getAttribute("data-sf-tname") || "table").replace(/[^\w.-]+/g, "_") || "table") + ".csv";
        var blob = new Blob(["\ufeff" + extractTableRows(tblD, ",", true)], { type: "text/csv;charset=utf-8" });
        var url = URL.createObjectURL(blob), a = document.createElement("a");
        a.href = url; a.download = name; document.body.appendChild(a); a.click(); a.remove();
        setTimeout(function () { URL.revokeObjectURL(url); }, 1000);
        flashBtn(csvBtn, "\u2713 CSV");
      }
      return;
    }
    var refLink = e.target && e.target.closest && e.target.closest("a.sf-ref, [data-sf-href]");
    if (refLink) {
      var href = refLink.getAttribute("href") || refLink.getAttribute("data-sf-href") || "";
      if (href.charAt(0) === "#") {
        e.preventDefault();
        var tIdx = parseInt(refLink.getAttribute("data-sf-tab"), 10);
        if (!isNaN(tIdx) && tIdx >= 0 && tIdx < views.length && tIdx !== active) activate(tIdx);
        var dest = document.getElementById(href.slice(1));
        if (dest) {
          dest.classList.remove("sf-ref-flash");
          void dest.offsetWidth;
          dest.classList.add("sf-ref-flash");
          if (dest.scrollIntoView) dest.scrollIntoView({ behavior: "smooth", block: "center" });
          setTimeout(function () { dest.classList.remove("sf-ref-flash"); }, 1400);
        }
      }
      return;
    }
    var th = e.target && e.target.closest && e.target.closest('table.sf-table[data-sf-sortable="1"] thead th');
    if (th) {
      var tr = th.parentElement, tbl = th.closest("table"), tbody = tbl && tbl.tBodies[0];
      if (!tr || !tbody) return;
      var colIdx = Array.prototype.indexOf.call(tr.children, th);
      if (colIdx < 0) return;
      var asc = th.getAttribute("aria-sort") !== "ascending";
      Array.prototype.forEach.call(tr.children, function (cell) { cell.removeAttribute("aria-sort"); });
      th.setAttribute("aria-sort", asc ? "ascending" : "descending");
      var rows = Array.prototype.slice.call(tbody.rows);
      rows.sort(function (ra, rb) {
        var ca = ra.cells[colIdx], cb = rb.cells[colIdx];
        var na = ca && ca.getAttribute("data-sf-num"), nb = cb && cb.getAttribute("data-sf-num");
        if (na !== null && nb !== null) return (parseFloat(na) - parseFloat(nb)) * (asc ? 1 : -1);
        if (na !== null) return asc ? -1 : 1;
        if (nb !== null) return asc ? 1 : -1;
        var sa = (ca && (ca.getAttribute("data-sf-str") || ca.textContent) || "").trim();
        var sb = (cb && (cb.getAttribute("data-sf-str") || cb.textContent) || "").trim();
        return sa.localeCompare(sb, undefined, { numeric: true, sensitivity: "base" }) * (asc ? 1 : -1);
      });
      rows.forEach(function (r) { tbody.appendChild(r); });
    }
  });
})();
"""


_TOOLTIP_CSS = """
svg .sf-hit { cursor: pointer; pointer-events: all; transition: fill-opacity .1s ease; }
svg .sf-hit:hover { fill-opacity: 1; stroke: #ffffff; stroke-width: 1.5; }
svg .sf-mark { cursor: pointer; pointer-events: all; }
svg use.sf-mark { pointer-events: bounding-box; }
svg rect.sf-mark:hover, svg circle.sf-mark:hover, svg ellipse.sf-mark:hover, svg polygon.sf-mark:not(.sf-band):hover, svg use.sf-mark:hover { filter: brightness(1.1); }
svg g.sf-mark:hover { filter: brightness(1.05) drop-shadow(0 2px 5px rgba(15, 23, 42, .18)); }
svg .sf-leg-hit { cursor: pointer; pointer-events: all; transition: fill-opacity .12s; }
svg .sf-leg-hit:hover { fill-opacity: .11; }
svg .sf-series-off, svg .sf-fseries-off { display: none !important; }
svg .sf-series-dim:not(.sf-hit), svg .sf-fseries-dim:not(.sf-hit) { opacity: .16 !important; transition: opacity .12s; }
svg [data-sf-leg-txt], svg [data-sf-fleg-txt] { transition: fill-opacity .12s, opacity .12s; }
svg [data-sf-leg-txt].sf-leg-off, svg [data-sf-fleg-txt].sf-leg-off { fill-opacity: .36; opacity: .36; text-decoration: line-through; }
svg foreignObject .sf-ref, svg foreignObject .sf-cite { cursor: pointer; color: var(--accent); pointer-events: auto; text-decoration: underline; text-decoration-thickness: 1px; text-underline-offset: 2px; }
svg [data-sf-leg-sw], svg [data-sf-fleg-sw] { transition: opacity .12s; }
svg [data-sf-leg-sw].sf-leg-off, svg [data-sf-fleg-sw].sf-leg-off { opacity: .25; }
.sf-tooltip {
  position: fixed; left: 0; top: 0; z-index: 9999; pointer-events: none;
  width: max-content; max-width: min(440px, calc(100vw - 24px)); padding: 7px 12px; border-radius: 7px;
  background: rgba(15, 23, 42, .95); color: #f8fafc; border: 1px solid rgba(148, 163, 184, .3);
  box-shadow: 0 10px 24px rgba(0, 0, 0, .34);
  font-family: var(--sf-font, system-ui, -apple-system, "Segoe UI", Roboto, Helvetica, Arial, sans-serif);
  font-size: .8rem; line-height: 1.44; font-variant-numeric: tabular-nums;
  white-space: pre-wrap; word-break: normal; overflow-wrap: break-word;
}
.sf-tip-hdr {
  display: flex; align-items: center; gap: 6px; font-weight: 650; color: #ffffff;
  margin-bottom: 4px; padding-bottom: 3px; border-bottom: 1px solid rgba(148, 163, 184, .22);
}
.sf-tip-dot { width: 8px; height: 8px; border-radius: 50%; flex-shrink: 0; box-shadow: 0 0 0 1px rgba(255, 255, 255, .45); }
.sf-tip-row { display: flex; justify-content: space-between; align-items: baseline; gap: 14px; }
.sf-tip-srow { display: flex; align-items: baseline; justify-content: space-between; gap: 14px; }
.sf-tip-sname { display: inline-flex; align-items: center; gap: 6px; color: #e2e8f0; min-width: 0; }
.sf-tip-srow > .sf-tip-v { flex-shrink: 0; white-space: nowrap; }
.sf-tip-sub { padding-left: 14px; font-size: .75rem; color: #cbd5e1; }
.sf-tip-k { color: #cbd5e1; flex-shrink: 0; white-space: nowrap; }
.sf-tip-v { font-weight: 600; color: #ffffff; text-align: right; min-width: 0; }
.sf-tip-inline { color: #f1f5f9; }
.sf-tip-vi { font-weight: 600; color: #ffffff; }
.sf-tip-line { color: #f1f5f9; }
.sf-tooltip .katex { font-size: 1.05em; white-space: nowrap; }
.sf-tooltip .sf-math-disp { display: block; text-align: center; margin: .25em 0; }

/* Full-screen vector Lightbox with pan & zoom */
.sf-lightbox {
  position: fixed; inset: 0; z-index: 9990; display: flex; flex-direction: column;
  background: rgba(15, 23, 42, .88); backdrop-filter: blur(5px); color: #f8fafc;
  font-family: var(--sf-font, system-ui, -apple-system, "Segoe UI", Roboto, Helvetica, Arial, sans-serif);
  user-select: none;
}
.sf-lb-bar {
  height: 48px; flex-shrink: 0; display: flex; align-items: center; gap: 8px; padding: 0 16px;
  background: rgba(15, 23, 42, .95); border-bottom: 1px solid #334155;
}
.sf-lb-title { flex: 1; min-width: 0; font-size: .92rem; font-weight: 600; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.sf-lb-zoom { font-size: .8rem; color: #94a3b8; min-width: 3.4rem; text-align: center; font-variant-numeric: tabular-nums; }
.sf-lb-bar button {
  font: inherit; font-size: .8rem; height: 30px; padding: 0 10px; border-radius: 6px;
  border: 1px solid #334155; background: #1e293b; color: #f8fafc; cursor: pointer;
  display: inline-flex; align-items: center; justify-content: center; gap: 4px; white-space: nowrap;
}
.sf-lb-bar button:hover { background: #273549; border-color: #64748b; }
.sf-lb-sep { width: 1px; height: 18px; background: #334155; margin: 0 2px; }
.sf-lb-view {
  flex: 1; min-height: 0; display: flex; align-items: center; justify-content: center;
  padding: 18px; overflow: hidden; cursor: grab; position: relative;
}
.sf-lb-view.sf-dragging { cursor: grabbing; }
.sf-lb-card {
  max-width: 100%; max-height: 100%; display: flex; align-items: center; justify-content: center;
  border-radius: 8px; overflow: hidden; box-shadow: 0 20px 50px rgba(0, 0, 0, .5); background: #ffffff;
}
.sf-lb-card > svg { display: block; width: min(94vw, calc((100vh - 96px) * var(--lb-w, 16) / var(--lb-h, 10))); height: auto; max-height: calc(100vh - 96px); }
.sf-lb-hint {
  position: absolute; bottom: 12px; left: 50%; transform: translateX(-50%);
  font-size: .74rem; color: #cbd5e1; background: rgba(15, 23, 42, .78); border: 1px solid rgba(148, 163, 184, .24);
  padding: 3px 10px; border-radius: 999px; pointer-events: none;
}
@media print { .sf-tooltip, .sf-lightbox { display: none !important; } }
svg foreignObject { overflow: visible; }
.sf-fo-math-disp { display: block; text-align: center; margin: .4em 0; }
.katex svg { display: block; position: absolute; width: 100%; height: inherit; max-width: none; max-height: none; pointer-events: none; }
"""

_SHARED_JS = r"""
(function () {
  "use strict";
  var SVG_NS = "http://www.w3.org/2000/svg";
  var fontEl = document.getElementById("sf-fonts");
  var katexCssEl = document.getElementById("sf-katex-css");
  var dataEl = document.getElementById("sf-data");
  var DATA = null;
  var tipsEnabled = true;
  if (dataEl) {
    try { DATA = JSON.parse(dataEl.textContent); } catch (e) {}
    if (DATA && DATA.tooltips === false) tipsEnabled = false;
  }

  // ---- Packaged KaTeX math rendering & visibility-aware box autofit --------
  function isLaidOut(root) {
    if (!root || !root.getClientRects) return false;
    return root.getClientRects().length > 0;
  }

  function fitBoxes(root) {
    if (!root || !root.querySelectorAll || !isLaidOut(root)) return;
    var boxes = root.querySelectorAll("[data-sf-autofit]");
    var groups = {};
    for (var j = 0; j < boxes.length; j++) {
      var box = boxes[j];
      var maxH = parseFloat(box.getAttribute("data-sf-maxh")) || 0;
      var maxW = parseFloat(box.getAttribute("data-sf-maxw")) || 0;
      var baseSz = parseFloat(box.getAttribute("data-sf-basesz")) || 20;
      var minSz = parseFloat(box.getAttribute("data-sf-autofit")) || 10;
      if (maxH <= 0) continue;
      if (box.getAttribute("data-sf-fitmode") === "scale") {
        box.style.transform = "";
        var sw = box.scrollWidth, sh = box.scrollHeight;
        var availW = maxW > 0 ? Math.max(maxW - 8, 10) : 0;
        var availH = Math.max(maxH - 4, 10);
        if ((availW > 0 && sw > availW + 0.5) || sh > availH + 0.5) {
          var sc = Math.min(availW > 0 ? availW / sw : 1, availH / sh, 1);
          box.style.transformOrigin = box.getAttribute("data-sf-fitorigin") || "center center";
          box.style.transform = "scale(" + sc.toFixed(4) + ")";
        }
      } else if (baseSz > minSz) {
        var chosenSz = baseSz;
        box.style.fontSize = baseSz.toFixed(2) + "px";
        if (box.scrollHeight > maxH + 1) {
          var lo = minSz, hi = baseSz;
          for (var step = 0; step < 8; step++) {
            var mid = (lo + hi) / 2;
            box.style.fontSize = mid.toFixed(2) + "px";
            if (box.scrollHeight <= maxH + 1) lo = mid; else hi = mid;
          }
          chosenSz = lo;
          box.style.fontSize = lo.toFixed(2) + "px";
        }
        var gKey = box.getAttribute("data-sf-fitgroup");
        if (gKey) {
          var hostSvg = box.closest ? box.closest("svg") : null;
          var scopeIdx = hostSvg ? (hostSvg.getAttribute("data-sf-gscope") || "") : "";
          if (hostSvg && !scopeIdx) {
            scopeIdx = String(j + 1);
            hostSvg.setAttribute("data-sf-gscope", scopeIdx);
          }
          var fullKey = scopeIdx + ":" + gKey;
          if (!groups[fullKey]) groups[fullKey] = [];
          groups[fullKey].push({ el: box, sz: chosenSz, base: baseSz });
        }
      }
    }
    var gNames = Object.keys(groups);
    for (var gi = 0; gi < gNames.length; gi++) {
      var list = groups[gNames[gi]];
      if (list.length < 2) continue;
      var minG = list[0].sz, maxB = list[0].base;
      for (var k = 1; k < list.length; k++) {
        if (list[k].sz < minG) minG = list[k].sz;
        if (list[k].base > maxB) maxB = list[k].base;
      }
      if (minG >= 0.65 * maxB) {
        for (var m = 0; m < list.length; m++) {
          list[m].el.style.fontSize = minG.toFixed(2) + "px";
        }
      }
    }
  }

  function renderMath(root, htmlOnly) {
    if (!root || !root.querySelectorAll) return;
    if (typeof window.katex !== "undefined") {
      var nodes = root.querySelectorAll(".sf-math[data-sf-tex]");
      for (var i = 0; i < nodes.length; i++) {
        var m = nodes[i];
        if (!htmlOnly && m.getAttribute("data-sf-katex") === "1") continue;
        var tex = m.getAttribute("data-sf-tex") || "";
        var disp = m.getAttribute("data-sf-display") === "1";
        try {
          window.katex.render(tex, m, {
            displayMode: disp,
            output: htmlOnly ? "html" : "htmlAndMathml",
            throwOnError: false,
            strict: "ignore"
          });
        } catch (err) {}
        m.setAttribute("data-sf-katex", "1");
      }
    }
    fitBoxes(root);
  }

  // Currency-safe client-side math tokenizer & KaTeX DOM builder (for tooltips, TOC, tabs, controls & lightbox).
  var DEF_CURR_RE = /^\$(?:\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?\s?(?:[KkMmBbTt]|[Bb]n|[Mm]n|[Tt]rn)\b)(?![\w$\\^_{])/;
  var CURR_PROSE_RE = /^\d[\d,]*(?:\.\d+)?(?:[\/\-–—][A-Za-z]{2,}|[\s),.;:!?\/\-–—]+[A-Za-z]{2,})/;

  function findUnescapedJs(s, sub, start) {
    var pos = start, n = s.length;
    while (pos < n) {
      var idx = s.indexOf(sub, pos);
      if (idx < 0) return -1;
      var bs = 0, k = idx - 1;
      while (k >= 0 && s.charAt(k) === "\\") { bs++; k--; }
      if (bs % 2 === 0) return idx;
      pos = idx + 1;
    }
    return -1;
  }

  function isValidDollarCloseJs(s, openIdx, closeIdx) {
    var inner = s.slice(openIdx + 1, closeIdx);
    if (!inner || /^\s/.test(inner) || /\s$/.test(inner)) return false;
    var lastCh = inner.charAt(inner.length - 1);
    if (lastCh === "(" || lastCh === "[" || lastCh === "{") return false;
    if (inner.indexOf("\n\n") >= 0 || inner.indexOf("\r\n\r\n") >= 0) return false;
    if (CURR_PROSE_RE.test(inner)) return false;
    var afterIdx = closeIdx + 1;
    if (afterIdx < s.length) {
      var ac = s.charAt(afterIdx);
      if (/[0-9A-Za-z$\\]/.test(ac)) return false;
    }
    return true;
  }

  function tokenizeMathJs(text) {
    var s = text == null ? "" : String(text);
    if (!s || (s.indexOf("$") < 0 && s.indexOf("\\(") < 0 && s.indexOf("\\[") < 0)) {
      return { segs: [{ t: s, m: false, d: false }], hasMath: false };
    }
    var segs = [], buf = "", hasMath = false, i = 0, n = s.length;
    function flush() { if (buf) { segs.push({ t: buf, m: false, d: false }); buf = ""; } }
    while (i < n) {
      var ch = s.charAt(i);
      if (ch === "\\" && i + 1 < n) {
        var nxt = s.charAt(i + 1);
        if (nxt === "$") { buf += "$"; i += 2; continue; }
        if (nxt === "(" || nxt === "[") {
          var closeTok = nxt === "(" ? "\\)" : "\\]";
          var endP = findUnescapedJs(s, closeTok, i + 2);
          if (endP >= 0) {
            var inP = s.slice(i + 2, endP).trim();
            if (inP) {
              flush();
              segs.push({ t: inP, m: true, d: nxt === "[" });
              hasMath = true;
              i = endP + 2;
              continue;
            }
          }
        }
      }
      if (ch === "$") {
        if (i + 1 < n && s.charAt(i + 1) === "$") {
          var endD = findUnescapedJs(s, "$$", i + 2);
          if (endD >= 0) {
            var inD = s.slice(i + 2, endD).trim();
            if (inD) {
              flush();
              segs.push({ t: inD, m: true, d: true });
              hasMath = true;
              i = endD + 2;
              continue;
            }
          }
          buf += "$$"; i += 2; continue;
        }
        var prevCh = i > 0 ? s.charAt(i - 1) : "";
        if (!/[0-9A-Za-z]/.test(prevCh)) {
          var mCurr = DEF_CURR_RE.exec(s.slice(i));
          if (mCurr) { buf += mCurr[0]; i += mCurr[0].length; continue; }
        }
        var canOpen = i + 1 < n && !/\s/.test(s.charAt(i + 1)) && s.charAt(i + 1) !== "$" && !/[0-9A-Za-z]/.test(prevCh);
        if (canOpen) {
          var searchFrom = i + 2, matchedEnd = -1;
          while (searchFrom < n) {
            var cand = findUnescapedJs(s, "$", searchFrom);
            if (cand < 0) break;
            if (s.slice(i + 1, cand).indexOf("\n\n") >= 0) break;
            if (isValidDollarCloseJs(s, i, cand)) { matchedEnd = cand; break; }
            var bCand = cand > 0 ? s.charAt(cand - 1) : " ";
            if (cand + 1 < n) {
              var aCand = s.charAt(cand + 1);
              if (/[0-9$]/.test(aCand) || ((/\s/.test(bCand) || "([{".indexOf(bCand) >= 0) && !/\s/.test(aCand))) break;
            }
            searchFrom = cand + 1;
          }
          if (matchedEnd >= 0) {
            var inM = s.slice(i + 1, matchedEnd).trim();
            if (inM) {
              flush();
              segs.push({ t: inM, m: true, d: false });
              hasMath = true;
              i = matchedEnd + 1;
              continue;
            }
          }
        }
      }
      buf += ch;
      i++;
    }
    flush();
    return { segs: segs, hasMath: hasMath };
  }

  function setRichText(node, text, targetDoc) {
    if (!node) return;
    var s = text == null ? "" : String(text);
    var doc = targetDoc || node.ownerDocument || document;
    if (!s || typeof window.katex === "undefined" || (s.indexOf("$") < 0 && s.indexOf("\\(") < 0 && s.indexOf("\\[") < 0)) {
      node.textContent = s;
      return;
    }
    var tok = tokenizeMathJs(s);
    if (!tok.hasMath) {
      node.textContent = tok.segs.map(function (g) { return g.t; }).join("");
      return;
    }
    node.replaceChildren();
    for (var i = 0; i < tok.segs.length; i++) {
      var seg = tok.segs[i];
      if (!seg.m) {
        if (seg.t) node.appendChild(doc.createTextNode(seg.t));
        continue;
      }
      var sp = doc.createElement("span");
      sp.className = seg.d ? "sf-math sf-math-disp" : "sf-math";
      try {
        sp.innerHTML = window.katex.renderToString(seg.t, {
          displayMode: seg.d,
          output: "html",
          throwOnError: false,
          strict: "ignore"
        });
      } catch (err) {
        sp.textContent = seg.d ? ("$$" + seg.t + "$$") : ("$" + seg.t + "$");
      }
      node.appendChild(sp);
    }
  }

  function makeRichEl(tag, cls, text) {
    var e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text !== undefined) setRichText(e, text);
    return e;
  }

  function visualTipLen(s) {
    if (!s) return 0;
    return String(s).replace(/\\[A-Za-z]+/g, "M").replace(/[${}^_]/g, "").length;
  }

  // ---- Optional gzip+base64 SVG payloads (compress=True) -------------------
  // Items carry either plain markup in .s or packed markup in .z; packed items
  // are decoded on first use only and the result is cached back into .s.
  function b64ToBytes(b64) {
    if (typeof Uint8Array.fromBase64 === "function") return Uint8Array.fromBase64(b64);
    var bin = atob(b64), n = bin.length, out = new Uint8Array(n);
    for (var i = 0; i < n; i++) out[i] = bin.charCodeAt(i);
    return out;
  }

  function gunzipText(b64) {
    if (typeof DecompressionStream === "undefined") {
      return Promise.reject(new Error("this browser cannot decompress the embedded figures (no DecompressionStream support)"));
    }
    var stream = new Blob([b64ToBytes(b64)]).stream().pipeThrough(new DecompressionStream("gzip"));
    return new Response(stream).text();
  }

  function loadSvg(item) {
    if (typeof item.s === "string") return Promise.resolve(item.s);
    if (!item._load) {
      item._load = gunzipText(item.z).then(function (svg) { item.s = svg; item.z = null; return svg; });
    }
    return item._load;
  }

  // Calls done(svgs) synchronously when every item is already decoded, so the
  // uncompressed (and cached) path behaves exactly like plain inline markup.
  function withSvgs(items, done, fail) {
    if (items.every(function (it) { return typeof it.s === "string"; })) {
      done(items.map(function (it) { return it.s; }));
      return;
    }
    Promise.all(items.map(loadSvg)).then(done, fail || function (err) { console.error("SvgFlow:", err); });
  }

  function makeEl(tag, cls, text) {
    var e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text !== undefined) e.textContent = text;
    return e;
  }

  // ---- Standalone SVG & High-DPI PNG export --------------------------------
  function embedFontsInSvg(rawSvg) {
    var svg = rawSvg;
    if (typeof window.katex !== "undefined" && svg.indexOf("data-sf-tex=") >= 0) {
      try {
        if (typeof document !== "undefined" && document.body) {
          var sz = parseSvgSize(svg);
          var probe = makeEl("div");
          probe.style.cssText = "position:fixed;left:-99999px;top:0;visibility:hidden;pointer-events:none;width:" + sz.w + "px;height:" + sz.h + "px;";
          probe.innerHTML = svg;
          document.body.appendChild(probe);
          try {
            renderMath(probe, true);
            var probeSvg = probe.querySelector("svg");
            if (probeSvg) svg = new XMLSerializer().serializeToString(probeSvg);
          } finally {
            probe.remove();
          }
        } else if (typeof DOMParser !== "undefined") {
          var doc = new DOMParser().parseFromString(svg, "image/svg+xml");
          if (doc && doc.documentElement && !doc.querySelector("parsererror")) {
            renderMath(doc.documentElement, true);
            svg = new XMLSerializer().serializeToString(doc.documentElement);
          }
        }
      } catch (e) {}
    }
    var cssParts = [];
    if (fontEl && fontEl.textContent.trim()) cssParts.push(fontEl.textContent.trim());
    if (katexCssEl && katexCssEl.textContent.trim() && svg.indexOf("katex") >= 0) {
      cssParts.push(katexCssEl.textContent.trim());
      cssParts.push("svg foreignObject{overflow:visible}.sf-fo-math-disp{display:block;text-align:center;margin:.4em 0}");
    }
    if (!cssParts.length) return svg;
    var css = cssParts.join("\n");
    return svg.replace(/<svg[^>]*>/, function (m) { return m + "<style>" + css + "</style>"; });
  }

  function parseSvgSize(rawSvg) {
    var tagM = rawSvg.match(/<svg[^>]*>/);
    var tag = tagM ? tagM[0] : "";
    var wM = tag.match(/\bwidth=(["'])([0-9.]+)\1/);
    var hM = tag.match(/\bheight=(["'])([0-9.]+)\1/);
    if (wM && hM) return { w: parseFloat(wM[2]) || 800, h: parseFloat(hM[2]) || 500 };
    var vbM = tag.match(/\bviewBox=(["'])\s*[-0-9.]+\s+[-0-9.]+\s+([0-9.]+)\s+([0-9.]+)\s*\1/);
    if (vbM) return { w: parseFloat(vbM[2]) || 800, h: parseFloat(vbM[3]) || 500 };
    return { w: 800, h: 500 };
  }

  function triggerDownload(url, filename, revoke) {
    var a = makeEl("a");
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    a.remove();
    if (revoke) setTimeout(function () { URL.revokeObjectURL(url); }, 1200);
  }

  function downloadSvg(rawSvg, baseName) {
    var svg = embedFontsInSvg(rawSvg);
    var url = URL.createObjectURL(new Blob([svg], { type: "image/svg+xml" }));
    triggerDownload(url, (baseName || "figure") + ".svg", true);
  }

  function flashBtn(btn, label) {
    if (!btn) return;
    var orig = btn.dataset.origLabel || btn.textContent;
    btn.dataset.origLabel = orig;
    btn.textContent = label;
    clearTimeout(btn._flashTimer);
    btn._flashTimer = setTimeout(function () { btn.textContent = orig; }, 1400);
  }

  function svgToPngBlob(rawSvg, callback) {
    var svg = embedFontsInSvg(rawSvg);
    var sz = parseSvgSize(svg);
    var maxScale = Math.sqrt(16000000 / Math.max(1, sz.w * sz.h));
    var scale = Math.max(1, Math.min(2, maxScale));
    var cw = Math.max(1, Math.round(sz.w * scale));
    var ch = Math.max(1, Math.round(sz.h * scale));
    var img = new Image();
    img.onload = function () {
      var canvas = document.createElement("canvas");
      canvas.width = cw;
      canvas.height = ch;
      var ctx = canvas.getContext("2d");
      ctx.fillStyle = "#ffffff";
      ctx.fillRect(0, 0, cw, ch);
      ctx.drawImage(img, 0, 0, cw, ch);
      canvas.toBlob(function (blob) { callback(blob); }, "image/png");
    };
    img.onerror = function () { callback(null); };
    img.src = "data:image/svg+xml;charset=utf-8," + encodeURIComponent(svg);
  }

  function downloadPng(rawSvg, baseName, btn) {
    svgToPngBlob(rawSvg, function (blob) {
      if (!blob) { flashBtn(btn, "! Error"); return; }
      triggerDownload(URL.createObjectURL(blob), (baseName || "figure") + ".png", true);
      flashBtn(btn, "\u2713 PNG");
    });
  }

  function copyPng(rawSvg, baseName, btn) {
    if (navigator.clipboard && navigator.clipboard.write && typeof ClipboardItem !== "undefined") {
      svgToPngBlob(rawSvg, function (blob) {
        if (!blob) { flashBtn(btn, "! Error"); return; }
        navigator.clipboard.write([new ClipboardItem({ "image/png": blob })]).then(
          function () { flashBtn(btn, "\u2713 Copied"); },
          function () {
            triggerDownload(URL.createObjectURL(blob), (baseName || "figure") + ".png", true);
            flashBtn(btn, "\u2913 Saved");
          }
        );
      });
    } else {
      downloadPng(rawSvg, baseName, btn);
    }
  }

  // ---- Coordinate transform helpers ----------------------------------------
  function screenToLocal(ctm, clientX, clientY) {
    if (!ctm) return null;
    var det = ctm.a * ctm.d - ctm.b * ctm.c;
    if (Math.abs(det) < 1e-12) return null;
    var dx = clientX - ctm.e, dy = clientY - ctm.f;
    return {
      x: (ctm.d * dx - ctm.c * dy) / det,
      y: (-ctm.b * dx + ctm.a * dy) / det
    };
  }

  function localToScreen(ctm, lx, ly) {
    return {
      x: ctm.a * lx + ctm.c * ly + ctm.e,
      y: ctm.b * lx + ctm.d * ly + ctm.f
    };
  }

  function focusBoxFromEvent(svgEl, ev) {
    var targetNode = ev && ev.target;
    if (!svgEl || !targetNode) return null;
    var scopes = svgEl.querySelectorAll(".sf-plot-scope[data-sf-panel]");
    var node = targetNode, hitScope = null;
    while (node && node !== svgEl && node !== document) {
      if (node.classList && node.classList.contains("sf-plot-scope") && node.hasAttribute("data-sf-panel")) {
        hitScope = node;
        break;
      }
      node = node.parentNode;
    }
    if (!hitScope && typeof ev.clientX === "number") {
      for (var i = 0; i < scopes.length; i++) {
        var pAttr = scopes[i].getAttribute("data-sf-panel");
        var pp = pAttr ? pAttr.split(",").map(Number) : null;
        var loc = pp ? screenToLocal(scopes[i].getScreenCTM(), ev.clientX, ev.clientY) : null;
        if (loc && loc.x >= pp[0] && loc.x <= pp[2] && loc.y >= pp[1] && loc.y <= pp[3]) {
          hitScope = scopes[i];
          break;
        }
      }
    }
    if (!hitScope) return null;
    var panel = hitScope.getAttribute("data-sf-panel").split(",").map(Number);
    var svgCtm = svgEl.getScreenCTM(), scCtm = hitScope.getScreenCTM();
    if (!svgCtm || !scCtm) return null;
    var s0 = localToScreen(scCtm, panel[0], panel[1]);
    var s1 = localToScreen(scCtm, panel[2], panel[3]);
    var v0 = screenToLocal(svgCtm, s0.x, s0.y);
    var v1 = screenToLocal(svgCtm, s1.x, s1.y);
    if (!v0 || !v1) return null;
    var vb = (svgEl.getAttribute("viewBox") || "").trim().split(/\s+/).map(Number);
    var fullW = vb.length === 4 ? vb[2] : (parseFloat(svgEl.getAttribute("width")) || 800);
    var fullH = vb.length === 4 ? vb[3] : (parseFloat(svgEl.getAttribute("height")) || 500);
    var pad = 10;
    var x0 = Math.max(0, Math.min(v0.x, v1.x) - pad);
    var y0 = Math.max(0, Math.min(v0.y, v1.y) - pad);
    var x1 = Math.min(fullW, Math.max(v0.x, v1.x) + pad);
    var y1 = Math.min(fullH, Math.max(v0.y, v1.y) + pad);
    var bw = x1 - x0, bh = y1 - y0;
    if (bw <= 0 || bh <= 0 || (bw > fullW * 0.88 && bh > fullH * 0.88)) return null;
    return { x: x0, y: y0, w: bw, h: bh };
  }

  // ---- Full-screen Pan & Zoom Lightbox -------------------------------------
  var lb = makeEl("div", "sf-lightbox");
  lb.hidden = true;
  var lbBar = makeEl("div", "sf-lb-bar");
  var lbTitle = makeEl("div", "sf-lb-title", "");
  var lbOutBtn = makeEl("button", null, "\u2212"); lbOutBtn.type = "button"; lbOutBtn.title = "Zoom out (-)";
  var lbZoomLbl = makeEl("span", "sf-lb-zoom", "100%");
  var lbInBtn = makeEl("button", null, "+"); lbInBtn.type = "button"; lbInBtn.title = "Zoom in (+)";
  var lbResetBtn = makeEl("button", null, "Reset"); lbResetBtn.type = "button"; lbResetBtn.title = "Reset zoom (0)";
  var lbCpBtn = makeEl("button", null, "\u29c9 PNG"); lbCpBtn.type = "button"; lbCpBtn.title = "Copy as PNG";
  var lbPngBtn = makeEl("button", null, "\u2913 PNG"); lbPngBtn.type = "button"; lbPngBtn.title = "Download PNG";
  var lbSvgBtn = makeEl("button", null, "\u2913 SVG"); lbSvgBtn.type = "button"; lbSvgBtn.title = "Download SVG";
  var lbCloseBtn = makeEl("button", null, "\u2715"); lbCloseBtn.type = "button"; lbCloseBtn.title = "Close (Esc)";
  lbBar.append(lbTitle, lbOutBtn, lbZoomLbl, lbInBtn, lbResetBtn, makeEl("span", "sf-lb-sep"), lbCpBtn, lbPngBtn, lbSvgBtn, makeEl("span", "sf-lb-sep"), lbCloseBtn);
  var lbView = makeEl("div", "sf-lb-view");
  var lbCard = makeEl("div", "sf-lb-card");
  var lbHint = makeEl("div", "sf-lb-hint", "Scroll to zoom \u00b7 Drag to pan \u00b7 Double-click to reset \u00b7 Esc to close");
  lbView.append(lbCard, lbHint);
  lb.append(lbBar, lbView);
  document.body.appendChild(lb);

  var lbState = { rawSvg: "", baseName: "figure", svgEl: null, fullW: 800, fullH: 500, x: 0, y: 0, w: 800, h: 500, drag: null };

  function prefixLbIds(svg) {
    return svg
      .replace(/\bid=(["'])([^"']+)\1/g, "id=$1sflb_$2$1")
      .replace(/url\(#([^)\s]+)\)/g, "url(#sflb_$1)")
      .replace(/\b(xlink:href|href)=(["'])#([^"']+)\2/g, "$1=$2#sflb_$3$2");
  }

  function applyLbViewBox() {
    if (!lbState.svgEl) return;
    var s = lbState;
    var minW = s.fullW / 20, minH = s.fullH / 20;
    if (s.w < minW) { s.w = minW; s.h = minH; }
    if (s.w > s.fullW) { s.w = s.fullW; s.h = s.fullH; }
    var marginX = s.w * 0.15, marginY = s.h * 0.15;
    s.x = Math.max(-marginX, Math.min(s.fullW - s.w + marginX, s.x));
    s.y = Math.max(-marginY, Math.min(s.fullH - s.h + marginY, s.y));
    if (Math.abs(s.w - s.fullW) < 0.5) { s.x = 0; s.y = 0; s.w = s.fullW; s.h = s.fullH; }
    s.svgEl.setAttribute("viewBox", s.x.toFixed(2) + " " + s.y.toFixed(2) + " " + s.w.toFixed(2) + " " + s.h.toFixed(2));
    lbZoomLbl.textContent = Math.round(s.fullW / s.w * 100) + "%";
  }

  function zoomLbAt(factor, clientX, clientY) {
    var s = lbState;
    if (!s.svgEl) return;
    var pivotX = s.x + s.w / 2, pivotY = s.y + s.h / 2;
    if (typeof clientX === "number" && typeof clientY === "number") {
      var pt = screenToLocal(s.svgEl.getScreenCTM(), clientX, clientY);
      if (pt) { pivotX = pt.x; pivotY = pt.y; }
    }
    var newW = Math.max(s.fullW / 20, Math.min(s.fullW, s.w * factor));
    var ratio = newW / s.w;
    s.w = newW;
    s.h = s.fullH * (newW / s.fullW);
    s.x = pivotX - (pivotX - s.x) * ratio;
    s.y = pivotY - (pivotY - s.y) * ratio;
    applyLbViewBox();
  }

  function resetLbZoom() {
    lbState.x = 0; lbState.y = 0; lbState.w = lbState.fullW; lbState.h = lbState.fullH;
    applyLbViewBox();
  }

  function openLightbox(rawSvg, title, focusBox, baseName) {
    hideTip();
    var sz = parseSvgSize(rawSvg);
    lbState.rawSvg = rawSvg;
    lbState.baseName = baseName || "figure";
    lbState.fullW = sz.w;
    lbState.fullH = sz.h;
    setRichText(lbTitle, title || "Figure");
    lbCard.style.setProperty("--lb-w", String(sz.w));
    lbCard.style.setProperty("--lb-h", String(sz.h));
    lbCard.innerHTML = prefixLbIds(rawSvg);
    lb.hidden = false;
    renderMath(lbCard);
    lbState.svgEl = lbCard.querySelector("svg");
    if (focusBox && focusBox.w > 0 && focusBox.h > 0) {
      var aspect = sz.w / sz.h, boxAspect = focusBox.w / focusBox.h;
      var fw = focusBox.w, fh = focusBox.h, fx = focusBox.x, fy = focusBox.y;
      if (boxAspect > aspect) {
        var nh = fw / aspect; fy -= (nh - fh) / 2; fh = nh;
      } else {
        var nw = fh * aspect; fx -= (nw - fw) / 2; fw = nw;
      }
      lbState.x = fx; lbState.y = fy; lbState.w = fw; lbState.h = fh;
    } else {
      lbState.x = 0; lbState.y = 0; lbState.w = sz.w; lbState.h = sz.h;
    }
    applyLbViewBox();
  }

  function closeLightbox() {
    lb.hidden = true;
    lbCard.replaceChildren();
    lbState.svgEl = null;
    lbState.drag = null;
    lbView.classList.remove("sf-dragging");
    hideTip();
  }

  lbCloseBtn.addEventListener("click", closeLightbox);
  lbOutBtn.addEventListener("click", function () { zoomLbAt(1.25); });
  lbInBtn.addEventListener("click", function () { zoomLbAt(0.8); });
  lbResetBtn.addEventListener("click", resetLbZoom);
  lbCpBtn.addEventListener("click", function () { copyPng(lbState.rawSvg, lbState.baseName, lbCpBtn); });
  lbPngBtn.addEventListener("click", function () { downloadPng(lbState.rawSvg, lbState.baseName, lbPngBtn); });
  lbSvgBtn.addEventListener("click", function () { downloadSvg(lbState.rawSvg, lbState.baseName); });

  lbView.addEventListener("wheel", function (e) {
    if (lb.hidden || !lbState.svgEl) return;
    e.preventDefault();
    hideTip();
    zoomLbAt(e.deltaY < 0 ? 0.82 : (1 / 0.82), e.clientX, e.clientY);
  }, { passive: false });

  lbView.addEventListener("pointerdown", function (e) {
    if (lb.hidden || e.button !== 0) return;
    if (e.target === lbView) {
      lbState.drag = { backdropOnly: true, sx: e.clientX, sy: e.clientY, moved: false };
      return;
    }
    if (!lbState.svgEl) return;
    var ctm = lbState.svgEl.getScreenCTM();
    if (!ctm) return;
    lbState.drag = {
      backdropOnly: false,
      pointerId: e.pointerId,
      sx: e.clientX,
      sy: e.clientY,
      vx: lbState.x,
      vy: lbState.y,
      scaleX: ctm.a || 1,
      scaleY: ctm.d || 1,
      moved: false
    };
  });

  lbView.addEventListener("pointermove", function (e) {
    var d = lbState.drag;
    if (!d) return;
    var dx = e.clientX - d.sx, dy = e.clientY - d.sy;
    if (!d.moved && Math.hypot(dx, dy) > 3) {
      d.moved = true;
      if (!d.backdropOnly) {
        lbView.classList.add("sf-dragging");
        hideTip();
        if (lbView.setPointerCapture && d.pointerId !== undefined) {
          try { lbView.setPointerCapture(d.pointerId); } catch (err) {}
        }
      }
    }
    if (d.moved && !d.backdropOnly) {
      lbState.x = d.vx - dx / d.scaleX;
      lbState.y = d.vy - dy / d.scaleY;
      applyLbViewBox();
    }
  });

  function endLbDrag(e) {
    var d = lbState.drag;
    if (!d) return;
    lbState.drag = null;
    lbView.classList.remove("sf-dragging");
    if (d.backdropOnly && !d.moved && e && e.target === lbView) {
      closeLightbox();
    }
  }
  lbView.addEventListener("pointerup", endLbDrag);
  lbView.addEventListener("pointercancel", endLbDrag);

  lbCard.addEventListener("dblclick", function (e) {
    if (!lbState.svgEl) return;
    if (e.target && e.target.closest && e.target.closest(".sf-leg-hit")) return;
    e.stopPropagation();
    if (Math.abs(lbState.w - lbState.fullW) > 1) {
      resetLbZoom();
    } else {
      zoomLbAt(0.5, e.clientX, e.clientY);
    }
  });

  document.addEventListener("keydown", function (e) {
    if (lb.hidden) return;
    if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); closeLightbox(); }
    else if (e.key === "+" || e.key === "=") { e.preventDefault(); e.stopPropagation(); zoomLbAt(0.8); }
    else if (e.key === "-" || e.key === "_") { e.preventDefault(); e.stopPropagation(); zoomLbAt(1.25); }
    else if (e.key === "0") { e.preventDefault(); e.stopPropagation(); resetLbZoom(); }
    else if (["ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown", "PageUp", "PageDown", " ", "g", "G"].indexOf(e.key) >= 0) {
      e.preventDefault(); e.stopPropagation();
    }
  }, true);

  // ---- Interactive Legend Engine (hover highlight, click toggle, solo) -----
  var legendStateCache = new WeakMap();
  var hoveredLegScope = null, hoveredLegSid = null, hoveredLegIsFig = false;

  function findLegHit(node) {
    while (node && node !== document && node !== document.body) {
      if (node.classList && node.classList.contains("sf-leg-hit") && (node.hasAttribute("data-sf-leg") || node.hasAttribute("data-sf-fleg"))) {
        return node;
      }
      node = node.parentNode;
    }
    return null;
  }

  function findLegendScope(leg) {
    var isFig = leg.hasAttribute("data-sf-fleg");
    var wantCls = isFig ? "sf-fig-scope" : "sf-plot-scope";
    var node = leg;
    while (node && node !== document && node !== document.body) {
      if (node.classList && node.classList.contains(wantCls)) return { scope: node, isFig: isFig };
      node = node.parentNode;
    }
    return null;
  }

  function getLegendState(scopeG, isFig) {
    var st = legendStateCache.get(scopeG);
    if (st) return st;
    var attr = isFig ? "data-sf-fleg" : "data-sf-leg";
    var legEls = scopeG.querySelectorAll(".sf-leg-hit[" + attr + "]");
    var allSids = [];
    for (var i = 0; i < legEls.length; i++) {
      var s = legEls[i].getAttribute(attr);
      if (s !== null && allSids.indexOf(s) < 0) allSids.push(s);
    }
    st = { hidden: new Set(), allSids: allSids, isFig: isFig };
    legendStateCache.set(scopeG, st);
    return st;
  }

  function syncLegendScope(scopeG, isFig) {
    var st = getLegendState(scopeG, isFig);
    var sAttr = isFig ? "data-sf-fs" : "data-sf-s";
    var offCls = isFig ? "sf-fseries-off" : "sf-series-off";
    var dimCls = isFig ? "sf-fseries-dim" : "sf-series-dim";
    var tAttr = isFig ? "data-sf-fleg-txt" : "data-sf-leg-txt";
    var swAttr = isFig ? "data-sf-fleg-sw" : "data-sf-leg-sw";
    var seriesEls = scopeG.querySelectorAll("[" + sAttr + "]");
    for (var i = 0; i < seriesEls.length; i++) {
      var el = seriesEls[i], sid = el.getAttribute(sAttr);
      var isOff = st.hidden.has(sid);
      el.classList.toggle(offCls, isOff);
      var isDim = !isOff && hoveredLegScope === scopeG && hoveredLegIsFig === isFig && hoveredLegSid !== null && sid !== hoveredLegSid && !st.hidden.has(hoveredLegSid);
      el.classList.toggle(dimCls, isDim);
    }
    var txtEls = scopeG.querySelectorAll("[" + tAttr + "]");
    for (var j = 0; j < txtEls.length; j++) {
      txtEls[j].classList.toggle("sf-leg-off", st.hidden.has(txtEls[j].getAttribute(tAttr)));
    }
    var swEls = scopeG.querySelectorAll("[" + swAttr + "]");
    for (var k = 0; k < swEls.length; k++) {
      swEls[k].classList.toggle("sf-leg-off", st.hidden.has(swEls[k].getAttribute(swAttr)));
    }
  }

  function clearLegendHover() {
    if (hoveredLegScope) {
      var prev = hoveredLegScope, prevFig = hoveredLegIsFig;
      hoveredLegScope = null;
      hoveredLegSid = null;
      hoveredLegIsFig = false;
      syncLegendScope(prev, prevFig);
    }
  }

  function setLegendHover(scopeG, sid, isFig) {
    if (hoveredLegScope === scopeG && hoveredLegSid === sid && hoveredLegIsFig === isFig) return;
    if (hoveredLegScope && (hoveredLegScope !== scopeG || hoveredLegIsFig !== isFig)) {
      var old = hoveredLegScope, oldFig = hoveredLegIsFig;
      hoveredLegScope = null;
      hoveredLegSid = null;
      hoveredLegIsFig = false;
      syncLegendScope(old, oldFig);
    }
    hoveredLegScope = scopeG;
    hoveredLegSid = sid;
    hoveredLegIsFig = isFig;
    syncLegendScope(scopeG, isFig);
  }

  function soloLegendSeries(scopeG, sid, isFig) {
    var st = getLegendState(scopeG, isFig);
    if (st.allSids.length <= 1) {
      if (st.hidden.has(sid)) st.hidden.delete(sid); else st.hidden.add(sid);
    } else {
      var onlyThisVisible = !st.hidden.has(sid) && st.allSids.every(function (other) {
        return other === sid || st.hidden.has(other);
      });
      st.hidden.clear();
      if (!onlyThisVisible) {
        st.allSids.forEach(function (other) { if (other !== sid) st.hidden.add(other); });
      }
    }
    syncLegendScope(scopeG, isFig);
  }

  document.addEventListener("click", function (e) {
    var leg = findLegHit(e.target);
    if (!leg) return;
    var found = findLegendScope(leg);
    if (!found) return;
    e.stopPropagation();
    hideTip();
    var sid = leg.getAttribute(found.isFig ? "data-sf-fleg" : "data-sf-leg");
    if (e.altKey || e.metaKey || e.ctrlKey) {
      soloLegendSeries(found.scope, sid, found.isFig);
      return;
    }
    var st = getLegendState(found.scope, found.isFig);
    if (st.hidden.has(sid)) st.hidden.delete(sid); else st.hidden.add(sid);
    syncLegendScope(found.scope, found.isFig);
  });

  document.addEventListener("dblclick", function (e) {
    var leg = findLegHit(e.target);
    if (!leg) return;
    var found = findLegendScope(leg);
    if (!found) return;
    e.preventDefault();
    e.stopPropagation();
    hideTip();
    var sid = leg.getAttribute(found.isFig ? "data-sf-fleg" : "data-sf-leg");
    soloLegendSeries(found.scope, sid, found.isFig);
  });

  // ---- Tooltip & Nearest-Point Crosshair Engine ----------------------------
  var tip = makeEl("div", "sf-tooltip");
  tip.hidden = true;
  document.body.appendChild(tip);

  var svgScopesCache = new WeakMap();
  var curKey = null;
  var activeXhairG = null;

  function clearXhair() {
    if (activeXhairG) {
      activeXhairG.replaceChildren();
      activeXhairG = null;
    }
  }

  function hideTip() {
    curKey = null;
    tip.hidden = true;
    clearXhair();
  }

  function getSvgScopes(svgEl) {
    var cached = svgScopesCache.get(svgEl);
    if (cached) return cached;
    var nodes = svgEl.querySelectorAll(".sf-plot-scope[data-sf-box]");
    var list = [];
    for (var i = 0; i < nodes.length; i++) {
      var g = nodes[i];
      var bParts = (g.getAttribute("data-sf-box") || "").split(",").map(Number);
      if (bParts.length !== 4) continue;
      var linePts = [], scatterPts = [], bySeries = new Map();
      var ptEls = g.querySelectorAll("[data-sf-xy][data-sf-tip]");
      for (var j = 0; j < ptEls.length; j++) {
        var pe = ptEls[j];
        var xyParts = (pe.getAttribute("data-sf-xy") || "").split(",").map(Number);
        if (xyParts.length !== 2) continue;
        var sid = pe.getAttribute("data-sf-s") || "0";
        var item = {
          el: pe,
          cx: xyParts[0],
          cy: xyParts[1],
          sid: sid,
          color: pe.getAttribute("data-sf-c") || ""
        };
        var cls = pe.getAttribute("class") || "";
        if (cls.indexOf("sf-hit") >= 0 || cls.indexOf("sf-lpt") >= 0) {
          linePts.push(item);
          if (!bySeries.has(sid)) bySeries.set(sid, []);
          bySeries.get(sid).push(item);
        } else {
          scatterPts.push(item);
        }
      }
      var parametric = false;
      bySeries.forEach(function (arr) {
        var dir = 0;
        for (var k = 1; k < arr.length; k++) {
          var d = arr[k].cx - arr[k - 1].cx;
          if (Math.abs(d) > 1.5) {
            var sgn = d > 0 ? 1 : -1;
            if (dir !== 0 && sgn !== dir) { parametric = true; break; }
            dir = sgn;
          }
        }
      });
      list.push({
        g: g,
        x0: bParts[0],
        y0: bParts[1],
        x1: bParts[2],
        y1: bParts[3],
        linePts: linePts,
        bySeries: bySeries,
        scatterPts: scatterPts,
        parametric: parametric,
        xhairG: null
      });
    }
    svgScopesCache.set(svgEl, list);
    return list;
  }

  function findTipEl(node, excludeBand) {
    while (node && node !== document && node !== document.body) {
      if (node.hasAttribute && node.hasAttribute("data-sf-tip")) {
        var cls = node.getAttribute("class") || "";
        if (excludeBand && cls.indexOf("sf-band") >= 0) {
          node = node.parentNode;
          continue;
        }
        return node;
      }
      node = node.parentNode;
    }
    return null;
  }

  function findSvgEl(node) {
    while (node && node !== document && node !== document.body) {
      if (node.tagName && node.tagName.toLowerCase() === "svg") return node;
      node = node.parentNode;
    }
    return null;
  }

  function splitTipKeyVal(line) {
    var seps = [], depth = 0, inDollar = false;
    for (var i = 0; i < line.length - 1; i++) {
      var ch = line.charAt(i);
      if (ch === "\\" && i + 1 < line.length) {
        var nx = line.charAt(i + 1);
        if (nx === "(" || nx === "[") { depth++; i++; continue; }
        if ((nx === ")" || nx === "]") && depth > 0) { depth--; i++; continue; }
        if (nx === "$") { i++; continue; }
      }
      if (ch === "$") {
        inDollar = !inDollar;
      } else if (!inDollar) {
        if (ch === "(" || ch === "[" || ch === "{") depth++;
        else if ((ch === ")" || ch === "]" || ch === "}") && depth > 0) depth--;
        else if (depth === 0 && ch === ":" && line.charAt(i + 1) === " ") {
          if (i > 0 && i + 2 < line.length) seps.push(i);
        }
      }
    }
    if (!seps.length) return -1;
    if (seps.length === 1) return seps[0];
    var lastSep = seps[seps.length - 1];
    return lastSep <= 56 ? lastSep : seps[0];
  }

  function appendKeyValOrLine(parent, line, cls) {
    var sep = splitTipKeyVal(line);
    if (sep > 0) {
      var k = line.slice(0, sep), v = line.slice(sep + 2);
      var kl = visualTipLen(k), vl = visualTipLen(v);
      if (kl <= 36 && vl <= 28 && (kl + vl) <= 52) {
        var row = makeEl("div", cls || "sf-tip-row");
        row.append(makeRichEl("span", "sf-tip-k", k), makeRichEl("span", "sf-tip-v", v));
        parent.appendChild(row);
      } else {
        var inl = makeEl("div", cls || "sf-tip-inline");
        inl.append(makeRichEl("span", "sf-tip-k", k + ": "), makeRichEl("span", "sf-tip-vi", v));
        parent.appendChild(inl);
      }
    } else {
      parent.appendChild(makeRichEl("div", cls || "sf-tip-line", line));
    }
  }

  function renderSingleTip(target) {
    var text = target.getAttribute("data-sf-tip");
    if (!text) return false;
    var hdr = target.getAttribute("data-sf-h");
    var col = target.getAttribute("data-sf-c");
    var isCite = target.classList && target.classList.contains("sf-cite");
    var lines = text.split("\n");
    if (!hdr && !isCite && lines.length >= 1) {
      var sep0 = splitTipKeyVal(lines[0]);
      if (sep0 > 0) {
        var k0 = lines[0].slice(0, sep0), v0 = lines[0].slice(sep0 + 2);
        var k0l = visualTipLen(k0), v0l = visualTipLen(v0);
        if (k0l <= 56 && (v0l > 26 || (k0l + v0l) > 48 || (lines.length === 1 && v0.indexOf("=") >= 0))) {
          hdr = k0;
          lines = [v0].concat(lines.slice(1));
        }
      }
    }
    tip.replaceChildren();
    tip.style.borderLeft = (!hdr && col) ? ("3.5px solid " + col) : "";
    if (hdr) {
      var hRow = makeEl("div", "sf-tip-hdr");
      if (col) {
        var dot = makeEl("span", "sf-tip-dot");
        dot.style.background = col;
        hRow.appendChild(dot);
      }
      hRow.appendChild(makeRichEl("span", null, hdr));
      tip.appendChild(hRow);
    }
    lines.forEach(function (line) {
      if (isCite) tip.appendChild(makeRichEl("div", "sf-tip-line", line));
      else appendKeyValOrLine(tip, line);
    });
    return true;
  }

  function renderMultiTip(items) {
    if (items.length === 1) return renderSingleTip(items[0].el);
    tip.replaceChildren();
    tip.style.borderLeft = "";
    var parsed = items.map(function (it, idx) {
      var raw = it.el.getAttribute("data-sf-tip") || "";
      return {
        hdr: it.el.getAttribute("data-sf-h") || "",
        col: it.color || "#3b82f6",
        lines: raw.split("\n"),
        idx: idx
      };
    });
    var first0 = parsed[0].lines[0];
    var sharedFirst = parsed.every(function (p) { return p.lines.length >= 2 && p.lines[0] === first0; });
    if (sharedFirst) {
      tip.appendChild(makeRichEl("div", "sf-tip-hdr", first0));
      parsed.forEach(function (p) {
        var main = p.lines[1];
        var sep = splitTipKeyVal(main);
        var sName = p.hdr || (sep > 0 ? main.slice(0, sep) : ("Series " + (p.idx + 1)));
        var sVal = sep > 0 ? main.slice(sep + 2) : main;
        var row = makeEl("div", "sf-tip-srow");
        var left = makeEl("span", "sf-tip-sname");
        var dot = makeEl("span", "sf-tip-dot");
        dot.style.background = p.col;
        left.append(dot, makeRichEl("span", null, sName));
        row.append(left, makeRichEl("span", "sf-tip-v", sVal));
        tip.appendChild(row);
        for (var r = 2; r < p.lines.length; r++) {
          tip.appendChild(makeRichEl("div", "sf-tip-sub", p.lines[r]));
        }
      });
    } else {
      parsed.forEach(function (p) {
        var row = makeEl("div", "sf-tip-srow");
        var left = makeEl("span", "sf-tip-sname");
        var dot = makeEl("span", "sf-tip-dot");
        dot.style.background = p.col;
        var rowText = p.lines.join(" \u00b7 ");
        if (p.hdr && rowText.indexOf(p.hdr) !== 0) rowText = p.hdr + ": " + rowText;
        left.append(dot, makeRichEl("span", null, rowText));
        row.appendChild(left);
        tip.appendChild(row);
      });
    }
    return true;
  }

  function drawXhair(scope, anchorX, matched, isRingOnly) {
    if (activeXhairG && activeXhairG !== scope.xhairG) clearXhair();
    if (!scope.xhairG) {
      var g = document.createElementNS(SVG_NS, "g");
      g.setAttribute("class", "sf-xhair");
      g.setAttribute("pointer-events", "none");
      scope.g.appendChild(g);
      scope.xhairG = g;
    }
    var xg = scope.xhairG;
    xg.replaceChildren();
    if (anchorX !== null && !isRingOnly) {
      var ln = document.createElementNS(SVG_NS, "line");
      ln.setAttribute("x1", anchorX.toFixed(2));
      ln.setAttribute("x2", anchorX.toFixed(2));
      ln.setAttribute("y1", scope.y0.toFixed(2));
      ln.setAttribute("y2", scope.y1.toFixed(2));
      ln.setAttribute("stroke", "#64748b");
      ln.setAttribute("stroke-width", "1.15");
      ln.setAttribute("stroke-dasharray", "3.5,3.5");
      ln.setAttribute("opacity", "0.75");
      xg.appendChild(ln);
    }
    matched.forEach(function (pt) {
      var c = document.createElementNS(SVG_NS, "circle");
      c.setAttribute("cx", pt.cx.toFixed(2));
      c.setAttribute("cy", pt.cy.toFixed(2));
      if (isRingOnly) {
        c.setAttribute("r", "6.5");
        c.setAttribute("fill", "none");
        c.setAttribute("stroke", pt.color || "#2563eb");
        c.setAttribute("stroke-width", "1.75");
      } else {
        c.setAttribute("r", "4.8");
        c.setAttribute("fill", pt.color || "#2563eb");
        c.setAttribute("stroke", "#ffffff");
        c.setAttribute("stroke-width", "1.6");
      }
      xg.appendChild(c);
    });
    activeXhairG = xg;
  }

  function placeTip(x, y) {
    var pad = 12, gap = 14;
    var vw = window.innerWidth, vh = window.innerHeight;
    var rect = tip.getBoundingClientRect();
    var left = x + gap;
    var top = y - rect.height - 10;
    if (left + rect.width + pad > vw) left = x - rect.width - gap;
    if (left < pad) left = pad;
    if (top < pad) top = y + gap;
    if (top + rect.height + pad > vh) top = Math.max(pad, vh - rect.height - pad);
    tip.style.transform = "translate3d(" + Math.round(left) + "px," + Math.round(top) + "px,0)";
  }

  function isSeriesOff(el) {
    return !!(el && el.classList && (el.classList.contains("sf-series-off") || el.classList.contains("sf-fseries-off")));
  }

  function handlePointer(clientX, clientY, target) {
    if (lbState.drag && lbState.drag.moved) return;

    // 0. Interactive legend hover highlight
    var legHit = findLegHit(target);
    if (legHit) {
      var foundLeg = findLegendScope(legHit);
      if (curKey) hideTip();
      if (foundLeg) {
        var hoverSid = legHit.getAttribute(foundLeg.isFig ? "data-sf-fleg" : "data-sf-leg");
        setLegendHover(foundLeg.scope, hoverSid, foundLeg.isFig);
      }
      return;
    }
    if (hoveredLegScope) clearLegendHover();

    if (!tipsEnabled) return;

    // 1. Direct foreground discrete marks (bars, boxes, Gantt tasks, reference lines, scatter dots)
    var direct = findTipEl(target, true);
    if (direct && !isSeriesOff(direct)) {
      var dCls = direct.getAttribute("class") || "";
      if (dCls.indexOf("sf-hit") < 0 && dCls.indexOf("sf-lpt") < 0) {
        clearXhair();
        if (curKey !== direct) {
          curKey = direct;
          if (!renderSingleTip(direct)) { hideTip(); return; }
          tip.hidden = false;
        }
        placeTip(clientX, clientY);
        return;
      }
    }

    // 2. Plot-box nearest-point snap & multi-series vertical crosshair
    var svgEl = findSvgEl(target);
    if (svgEl) {
      var scopes = getSvgScopes(svgEl);
      for (var i = 0; i < scopes.length; i++) {
        var sc = scopes[i];
        var ctm = sc.g.getScreenCTM();
        var loc = screenToLocal(ctm, clientX, clientY);
        if (!loc) continue;
        var pad = 10;
        if (loc.x < sc.x0 - pad || loc.x > sc.x1 + pad || loc.y < sc.y0 - pad || loc.y > sc.y1 + pad) continue;

        if (sc.linePts.length > 0) {
          var matched = [], anchorX = null;
          if (sc.parametric) {
            var bestP = null, bestD2 = Infinity;
            for (var p = 0; p < sc.linePts.length; p++) {
              var lp = sc.linePts[p];
              if (isSeriesOff(lp.el)) continue;
              var d2 = (lp.cx - loc.x) * (lp.cx - loc.x) + (lp.cy - loc.y) * (lp.cy - loc.y);
              if (d2 < bestD2) { bestD2 = d2; bestP = lp; }
            }
            if (bestP) matched = [bestP];
          } else {
            var bestDx = Infinity, bestTie = Infinity;
            for (var q = 0; q < sc.linePts.length; q++) {
              var lq = sc.linePts[q];
              if (isSeriesOff(lq.el)) continue;
              var dx = Math.abs(lq.cx - loc.x), dy = Math.abs(lq.cy - loc.y);
              if (dx < bestDx - 0.25 || (Math.abs(dx - bestDx) <= 0.25 && dy < bestTie)) {
                bestDx = dx; bestTie = dy; anchorX = lq.cx;
              }
            }
            if (anchorX !== null) {
              sc.bySeries.forEach(function (arr) {
                var bestS = null, bestSDx = 1.25, bestSDy = Infinity;
                for (var k = 0; k < arr.length; k++) {
                  var cand = arr[k];
                  if (isSeriesOff(cand.el)) continue;
                  var cdx = Math.abs(cand.cx - anchorX), cdy = Math.abs(cand.cy - loc.y);
                  if (cdx <= bestSDx && (cdx < bestSDx - 0.2 || cdy < bestSDy)) {
                    bestSDx = cdx; bestSDy = cdy; bestS = cand;
                  }
                }
                if (bestS) matched.push(bestS);
              });
            }
          }
          if (matched.length > 0) {
            var key = matched.map(function (m) { return m.sid + ":" + m.cx + "," + m.cy; }).join("|");
            drawXhair(sc, anchorX, matched, false);
            if (curKey !== key) {
              curKey = key;
              renderMultiTip(matched);
              tip.hidden = false;
            }
            placeTip(clientX, clientY);
            return;
          }
        } else if (sc.scatterPts.length > 0) {
          var bestSc = null, bestScPx = 26;
          for (var sIdx = 0; sIdx < sc.scatterPts.length; sIdx++) {
            var sp = sc.scatterPts[sIdx];
            if (isSeriesOff(sp.el)) continue;
            var scr = localToScreen(ctm, sp.cx, sp.cy);
            var pxDist = Math.hypot(scr.x - clientX, scr.y - clientY);
            if (pxDist <= bestScPx) { bestScPx = pxDist; bestSc = sp; }
          }
          if (bestSc) {
            drawXhair(sc, null, [bestSc], true);
            if (curKey !== bestSc.el) {
              curKey = bestSc.el;
              renderSingleTip(bestSc.el);
              tip.hidden = false;
            }
            placeTip(clientX, clientY);
            return;
          }
        }
      }
    }

    // 3. Fallback: background shaded bands (.sf-band)
    var band = findTipEl(target, false);
    if (band && !isSeriesOff(band)) {
      clearXhair();
      if (curKey !== band) {
        curKey = band;
        if (!renderSingleTip(band)) { hideTip(); return; }
        tip.hidden = false;
      }
      placeTip(clientX, clientY);
      return;
    }

    if (curKey) hideTip();
  }

  document.addEventListener("pointermove", function (e) {
    if (e.pointerType === "touch") return;
    handlePointer(e.clientX, e.clientY, e.target);
  }, { passive: true });

  document.addEventListener("pointerdown", function (e) {
    if (e.pointerType === "touch") {
      handlePointer(e.clientX, e.clientY, e.target);
    }
  }, { passive: true });

  window.addEventListener("scroll", hideTip, true);
  window.addEventListener("blur", hideTip);
  document.addEventListener("keydown", function (e) {
    if (e.key !== "Shift" && e.key !== "Control" && e.key !== "Alt") hideTip();
  }, true);

  window.__sf = {
    data: DATA,
    loadSvg: loadSvg,
    withSvgs: withSvgs,
    downloadSvg: downloadSvg,
    downloadPng: downloadPng,
    copyPng: copyPng,
    openLightbox: openLightbox,
    closeLightbox: closeLightbox,
    focusBoxFromEvent: focusBoxFromEvent,
    renderMath: renderMath,
    setRichText: setRichText,
    fitBoxes: fitBoxes,
    isLightboxOpen: function () { return !lb.hidden; }
  };
})();
"""


def pack_text(text: str) -> str:
    """Gzip (level 9) and base64-encode ``text`` for embedding in an HTML page.

    ``mtime=0`` keeps the output byte-for-byte reproducible across runs. The
    page script reverses this with the browser's native ``DecompressionStream``.
    """
    return base64.b64encode(gzip.compress(text.encode("utf-8"), compresslevel=9, mtime=0)).decode("ascii")


def svg_field(svg: str, compress: bool) -> dict[str, str]:
    """Return the payload entry for one SVG: ``{"s": svg}`` or, compressed, ``{"z": packed}``.

    Compression is skipped for markup that would not shrink (tiny SVGs), so
    the page always receives the smaller of the two encodings.
    """
    if compress:
        packed = pack_text(svg)
        if len(packed) < len(svg):
            return {"z": packed}
    return {"s": svg}


def _page_font_css(page_font: str | None) -> str:
    """Return a ``:root { --sf-font: ...; }`` CSS override for a registered report/deck font."""
    if page_font is None:
        return ""
    spec = get_font(page_font)
    fam = spec.css_family()
    stack = f"{fam}, {_SYSTEM_FONT_STACK}" if spec.family == spec.name else fam
    return f"\n:root {{ --sf-font: {stack}; }}\n"


def build_html_page(
    title: str,
    css: str,
    fonts: set[str],
    body: str,
    payload: dict[str, Any],
    js: str,
    *,
    page_font: str | None = None,
    katex_tex: Sequence[str] | None = None,
) -> str:
    """Assemble a standalone UTF-8 HTML document with inline styles, font faces, JSON data and script."""
    # Escaping "<" keeps "</script>" (and "<!--") inside data from ending the script block.
    data = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")
    safe_title = html.escape(title)
    font_override = _page_font_css(page_font)
    use_katex = bool(katex_tex)
    katex_style_tag = f'<style id="sf-katex-css">{build_katex_css(katex_tex or ())}</style>\n' if use_katex else ""
    katex_js_prefix = f"{load_katex_js()}\n" if use_katex else ""
    return (
        "<!DOCTYPE html>\n"
        '<html lang="en">\n<head>\n<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        f'<meta name="generator" content="SvgFlow">\n<title>{safe_title}</title>\n'
        f"{katex_style_tag}"
        f"<style>{css}{_TOOLTIP_CSS}{font_override}</style>\n"
        f'<style id="sf-fonts">{font_face_css(fonts)}</style>\n'
        f"</head>\n<body>\n{body}\n"
        f'<script id="sf-data" type="application/json">{data}</script>\n'
        f"<script>{katex_js_prefix}{_SHARED_JS}\n{js}</script>\n"
        "</body>\n</html>\n"
    )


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
        max_width: _ReportMaxWidth = "auto",
        figure_width: _FigureWidthSpec = None,
        figure_align: BlockAlign = "left",
        table_align: BlockAlign = "left",
    ) -> None:
        """Create an empty report with a page ``title``, optional ``description``, ``font``, ``numbering``, ``toc``, ``references``, ``math``, ``max_width``, ``figure_width`` and default alignments."""
        if toc != "auto" and not isinstance(toc, bool):
            raise ValueError("toc must be True, False or 'auto'")
        if references_tab != "auto" and not isinstance(references_tab, bool):
            raise ValueError("references_tab must be True, False or 'auto'")
        norm_max_w = _normalize_report_max_width(max_width)
        _normalize_figure_width(figure_width, param_name="figure_width")
        norm_fig_al = _normalize_block_align(figure_align, "figure_align")
        norm_tbl_al = _normalize_block_align(table_align, "table_align")
        self.title, self.description, self.footer = title, description, footer
        self.font: str | None = resolve_font(font)
        self.tooltips = bool(tooltips)
        self.numbering = normalize_numbering_mode(numbering)
        self.toc: bool | Literal["auto"] = toc
        self.toc_title = str(toc_title)
        self.auto_references = bool(auto_references)
        self.references_title = str(references_title)
        self.references_tab: bool | Literal["auto"] = references_tab
        self.math = bool(math)
        self.max_width: str = norm_max_w
        self.figure_width: _FigureWidthSpec = figure_width
        self.figure_align: BlockAlign = norm_fig_al
        self.table_align: BlockAlign = norm_tbl_al
        self._refs = RefBook(self.numbering)
        self._tabs: list[_ReportTab] = []
        self._anchor_seq = 0
        if references is not None:
            self.addReferences(references)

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
        resolved = resolve_table_style(
            style,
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
        """Format ``text`` with currency-safe KaTeX math spans (when ``math=True``) and ``{ref:...}``/``{cite:...}`` links."""
        return format_html_segments(
            text,
            self._formatPlainHtmlWithRefs,
            enable_math=self.math,
            tex_sink=tex_sink,
            xhtml=False,
        )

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
            body_html = format_html_segments(e.text, html.escape, enable_math=self.math, tex_sink=tex_sink, xhtml=False)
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
        for panel in plots.panels(default_font=self.font):
            svg, used = panel.canvas._svgDocument(embed_fonts=False)
            if self.math:
                svg = upgrade_svg_math_text(svg)
            out.append((list(panel.labels), svg, used, float(panel.canvas.width)))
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
            cite_chunks.append(self.description)
        tab_primary_panels: dict[int, list[tuple[list[str], str, set[str], float]]] = {}
        block_svgs: dict[tuple[int, int], tuple[str, set[str]]] = {}
        block_df_panels: dict[tuple[int, int], list[tuple[list[str], str, set[str], float]]] = {}
        explicit_bib_tab: int | None = None
        has_user_sections = False

        for t, tab in enumerate(self._tabs):
            if tab.description:
                cite_chunks.append(tab.description)
            if tab.plots is not None:
                p_list = self._prerenderPlots(tab.plots)
                tab_primary_panels[t] = p_list
                for _, raw_svg, _, _ in p_list:
                    cite_chunks.append(raw_svg)
                    if tex_sink is not None:
                        self._scanSvgMath(raw_svg, tex_sink)
            if tab.caption_body:
                cite_chunks.append(tab.caption_body)
            for b, blk in enumerate(tab.blocks):
                bkind = blk["kind"]
                if bkind == "section":
                    has_user_sections = True
                    cite_chunks.append(str(blk["title"]))
                elif bkind == "text":
                    cite_chunks.extend(blk["paragraphs"])
                elif bkind == "kpis":
                    for card in blk["cards"]:
                        cite_chunks.append(card["value"] or "")
                        cite_chunks.append(card["label"] or "")
                        if card.get("sub"):
                            cite_chunks.append(str(card["sub"]))
                elif bkind == "equation":
                    if blk["caption"]:
                        cite_chunks.append(str(blk["caption"]))
                elif bkind == "html_table":
                    tbl_norm = blk["table"]
                    if tbl_norm.headers is not None:
                        cite_chunks.extend(str(h) for h in tbl_norm.headers)
                    for row_cells in tbl_norm.rows:
                        cite_chunks.extend(row_cells)
                    if blk["caption"]:
                        cite_chunks.append(str(blk["caption"]))
                elif bkind == "svg":
                    raw_svg, used = blk["canvas"]._svgDocument(embed_fonts=False)
                    if self.math:
                        raw_svg = upgrade_svg_math_text(raw_svg)
                    block_svgs[(t, b)] = (raw_svg, used)
                    cite_chunks.append(raw_svg)
                    if tex_sink is not None:
                        self._scanSvgMath(raw_svg, tex_sink)
                    if blk["title"]:
                        cite_chunks.append(str(blk["title"]))
                    if blk["caption"]:
                        cite_chunks.append(str(blk["caption"]))
                elif bkind == "df_plots":
                    p_list = self._prerenderPlots(blk["plots"])
                    block_df_panels[(t, b)] = p_list
                    for _, raw_svg, _, _ in p_list:
                        cite_chunks.append(raw_svg)
                        if tex_sink is not None:
                            self._scanSvgMath(raw_svg, tex_sink)
                    if blk["caption"]:
                        cite_chunks.append(str(blk["caption"]))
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
                collect_math_tex(tab.name, tex_sink)
            tab_plain_name = approx_math_plain_text(tab.name) if (self.math and has_math_tokens(tab.name)) else None
            tab_desc = self._resolvePlainTextRefs(tab.description) if tab.description else tab.description
            tab_desc_html = self._formatHtmlWithRefs(tab.description, tex_sink=tex_sink) if tab.description else None
            if tab.plots is not None:
                tab_obj: dict[str, Any] = {
                    "name": tab.name,
                    "description": tab_desc,
                    **self._serializePrerenderedPlots(tab.plots, tab_primary_panels[t], f"t{t}", compress, fonts, tex_sink),
                }
                if tab_plain_name and tab_plain_name != tab.name:
                    tab_obj["plain_name"] = tab_plain_name
                if tab_desc_html and ("sf-math" in tab_desc_html or "sf-ref" in tab_desc_html):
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
                if tab_desc_html and ("sf-math" in tab_desc_html or "sf-ref" in tab_desc_html):
                    tab_obj["description_html"] = tab_desc_html

            out_blocks: list[dict[str, Any]] = []
            for b, blk in enumerate(tab.blocks):
                bkind = blk["kind"]
                if bkind == "section":
                    plain_sec = self._resolvePlainTextRefs(str(blk["title"]))
                    toc_html = format_html_segments(plain_sec, html.escape, enable_math=self.math, tex_sink=tex_sink, xhtml=False)
                    sec_item: dict[str, Any] = {
                        "type": "section",
                        "level": blk["level"],
                        "num": blk["num"],
                        "title": plain_sec,
                        "title_html": self._formatHtmlWithRefs(blk["title"], tex_sink=tex_sink),
                        "id": blk["id"],
                    }
                    if "sf-math" in toc_html:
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
            "title": self.title,
            "tooltips": self.tooltips,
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
            collect_math_tex(self.toc_title, tex_sink)
        payload, fonts = self._payload(compress, tex_sink=tex_sink)
        shell_max_w = html.escape(self._resolveShellMaxWidth(payload), quote=True)
        title_html = format_html_segments(self.title, html.escape, enable_math=self.math, tex_sink=tex_sink, xhtml=False)
        page_title = approx_math_plain_text(self.title) if (self.math and has_math_tokens(self.title)) else self.title
        desc = f'\n<p class="sf-desc">{self._formatHtmlWithRefs(self.description, tex_sink=tex_sink)}</p>' if self.description else ""
        footer = (
            f"\n<footer>{format_html_segments(self.footer, html.escape, enable_math=self.math, tex_sink=tex_sink, xhtml=False)}</footer>"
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
            _CSS,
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
