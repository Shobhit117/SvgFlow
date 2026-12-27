"""Optional Playwright rendering engine for standalone KaTeX SVGs, high-DPI PNGs, and vector PDFs.

Playwright is strictly optional (``pip install "svgflow[playwright]"`` followed
by ``playwright install chromium``). Core SvgFlow layout, font measurement,
KaTeX box estimation, and pure-SVG generation remain 100% zero-CDN Python +
NumPy; this module is loaded lazily only when a caller opts into
``katex=True`` on standalone SVG exports or ``backend="playwright"`` /
:meth:`~svgflow.HtmlReport.export`.
"""

from __future__ import annotations

from contextlib import contextmanager
import importlib.util
import math
import os
from pathlib import Path
import re
from typing import TYPE_CHECKING, Any, Iterable, Iterator, Literal, Sequence

from .katex_bundle import (
    build_katex_css,
    load_katex_js,
    scan_markup_math_and_tips,
    upgrade_svg_math_text,
)
from .text_metrics import encode_font_face_css

if TYPE_CHECKING:
    from .canvas import Canvas
    from .html_report import HtmlReport
    from .presentation import Presentation

ExportBackend = Literal["inkscape", "playwright", "auto"]

_FOREIGN_OBJECT_MATH_CSS = (
    "svg foreignObject{overflow:visible}"
    ".sf-fo-math-disp{display:block;text-align:center;margin:.4em 0}"
    ".katex svg{display:block;position:absolute;width:100%;height:inherit;"
    "max-width:none;max-height:none;pointer-events:none}"
)

_INSTALL_HINT = (
    'Playwright export requires the optional "playwright" package and Chromium binary. '
    'Install them with:\n'
    '    pip install "svgflow[playwright]"\n'
    '    playwright install chromium'
)

_HYDRATE_SVGS_JS = r"""
(function () {
  "use strict";
  var roots = document.querySelectorAll(".sf-pw-svg-host");
  var out = [];
  for (var r = 0; r < roots.length; r++) {
    var host = roots[r];
    if (typeof window.katex !== "undefined") {
      var nodes = host.querySelectorAll(".sf-math[data-sf-tex]");
      for (var i = 0; i < nodes.length; i++) {
        var m = nodes[i];
        var tex = m.getAttribute("data-sf-tex") || "";
        var disp = m.getAttribute("data-sf-display") === "1";
        try {
          window.katex.render(tex, m, {
            displayMode: disp,
            output: "html",
            throwOnError: false,
            strict: "ignore"
          });
          m.removeAttribute("data-sf-tex");
          m.setAttribute("data-sf-katex", "1");
        } catch (err) {}
      }
    }
    var boxes = host.querySelectorAll("[data-sf-autofit]");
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
        box.style.fontSize = baseSz.toFixed(2) + "px";
        if (box.scrollHeight > maxH + 1) {
          var lo = minSz, hi = baseSz;
          for (var step = 0; step < 8; step++) {
            var mid = (lo + hi) / 2;
            box.style.fontSize = mid.toFixed(2) + "px";
            if (box.scrollHeight <= maxH + 1) lo = mid; else hi = mid;
          }
          box.style.fontSize = lo.toFixed(2) + "px";
        }
      }
    }
    var svgEl = host.querySelector("svg");
    out.push(svgEl ? new XMLSerializer().serializeToString(svgEl) : "");
  }
  return out;
})();
"""


def has_playwright() -> bool:
    """Return ``True`` when ``playwright.sync_api`` is importable in the active Python environment."""
    try:
        return importlib.util.find_spec("playwright.sync_api") is not None
    except (ImportError, ValueError):
        return False


def resolve_export_backend(
    backend: ExportBackend,
    *,
    export_type: str,
    allow_inkscape_svg: bool = False,
) -> Literal["inkscape", "playwright"]:
    """Normalize ``backend`` (``'inkscape'``, ``'playwright'``, or ``'auto'``) to a concrete engine."""
    key = str(backend).strip().lower()
    if key not in ("inkscape", "playwright", "auto"):
        raise ValueError(f"unexpected export backend {backend!r}; supported backends are: 'inkscape', 'playwright', 'auto'")
    if key == "inkscape":
        return "inkscape"
    if key == "playwright":
        return "playwright"
    if export_type == "svg" and not allow_inkscape_svg:
        return "playwright"
    return "playwright" if has_playwright() else "inkscape"


@contextmanager
def _chromium_browser() -> Iterator[Any]:
    """Launch a headless Playwright Chromium browser instance with actionable install errors."""
    try:
        from playwright.sync_api import Error as PlaywrightError, sync_playwright
    except ImportError as exc:
        raise RuntimeError(_INSTALL_HINT) from exc

    with sync_playwright() as pw:
        try:
            browser = pw.chromium.launch(headless=True)
        except PlaywrightError as exc:
            msg = str(exc)
            if "Executable doesn't exist" in msg or "playwright install" in msg.lower():
                raise RuntimeError(
                    "Playwright Chromium browser binary is not installed. Run:\n"
                    "    playwright install chromium"
                ) from exc
            raise RuntimeError(f"Playwright failed to launch headless Chromium: {msg}") from exc
        try:
            yield browser
        finally:
            browser.close()


def _wait_fonts_ready(page: Any) -> None:
    """Wait for ``document.fonts.ready`` so embedded WOFF/WOFF2 glyphs settle before capture."""
    page.evaluate("() => (document.fonts && document.fonts.ready) ? document.fonts.ready.then(() => true) : true")


def _inject_svg_style_block(serialized_svg: str, css_text: str) -> str:
    """Ensure ``xmlns`` attributes exist on root ``<svg>`` and embed ``<style>`` inside ``<defs>``."""
    svg = serialized_svg
    m_open = re.match(r"<svg\b[^>]*>", svg)
    if not m_open:
        return svg
    open_tag = m_open.group(0)
    if 'xmlns="' not in open_tag:
        open_tag = open_tag[:-1] + ' xmlns="http://www.w3.org/2000/svg">'
    if "xmlns:xlink=" not in open_tag and "xlink:href" in svg:
        open_tag = open_tag[:-1] + ' xmlns:xlink="http://www.w3.org/1999/xlink">'
    svg = open_tag + svg[m_open.end() :]
    if not css_text.strip():
        return svg
    style_el = f"<style>\n{css_text.strip()}\n</style>"
    if "<defs>" in svg:
        return svg.replace("<defs>", f"<defs>\n{style_el}", 1)
    return svg[: len(open_tag)] + f"\n<defs>\n{style_el}\n</defs>" + svg[len(open_tag) :]


def _build_svg_hydration_html(
    svgs: Sequence[str],
    *,
    font_css: str,
    katex_css: str,
    include_katex_js: bool,
) -> str:
    """Assemble an offline HTML harness mounting one or more upgraded SVGs for KaTeX/font hydration."""
    hosts = "\n".join(
        f'<div class="sf-pw-svg-host" style="display:inline-block;line-height:0">{s}</div>'
        for s in svgs
    )
    script_tag = f"<script>{load_katex_js()}</script>\n" if include_katex_js else ""
    return (
        "<!DOCTYPE html>\n"
        '<html lang="en"><head><meta charset="utf-8">\n'
        f"<style>\nhtml,body{{margin:0;padding:0;background:transparent}}\n{font_css}\n{katex_css}\n{_FOREIGN_OBJECT_MATH_CSS}\n</style>\n"
        f"</head><body>\n{hosts}\n{script_tag}</body></html>\n"
    )


def hydrate_standalone_katex_svgs(
    upgraded_svgs: Sequence[str],
    *,
    fonts: Iterable[str] = (),
    tex_expressions: Sequence[str] = (),
    embed_fonts: bool = True,
) -> list[str]:
    """Hydrate ``[data-sf-tex]`` nodes across ``upgraded_svgs`` into self-contained zero-JS standalone SVGs."""
    if not upgraded_svgs:
        return []
    needs_hydration = any("data-sf-tex=" in s for s in upgraded_svgs)
    font_css = encode_font_face_css(fonts) if embed_fonts else ""
    if not needs_hydration:
        return [_inject_svg_style_block(s, font_css) if font_css else s for s in upgraded_svgs]

    katex_css = build_katex_css(tex_expressions)
    combined_css = "\n".join(part for part in (font_css, katex_css, _FOREIGN_OBJECT_MATH_CSS) if part.strip())
    html_doc = _build_svg_hydration_html(
        upgraded_svgs,
        font_css=font_css,
        katex_css=katex_css,
        include_katex_js=True,
    )

    with _chromium_browser() as browser:
        page = browser.new_page(viewport={"width": 1280, "height": 800})
        page.set_content(html_doc, wait_until="load")
        _wait_fonts_ready(page)
        serialized: list[str] = page.evaluate(_HYDRATE_SVGS_JS)

    return [_inject_svg_style_block(svg_s, combined_css) for svg_s in serialized]


def render_standalone_katex_svg(canvas: Canvas, *, embed_fonts: bool = True) -> str:
    """Serialize ``canvas`` as a standalone vector SVG with pre-rendered offline KaTeX ``<foreignObject>`` math."""
    raw_svg, used_fonts = canvas._svgDocument(embed_fonts=False)
    tex_sink: list[str] = []
    upgraded = upgrade_svg_math_text(raw_svg, tex_sink=tex_sink)
    scan_markup_math_and_tips(upgraded, tex_sink, include_tips=False)
    if "data-sf-tex=" not in upgraded:
        return canvas._svgDocument(embed_fonts=embed_fonts)[0]
    return hydrate_standalone_katex_svgs(
        [upgraded],
        fonts=sorted(used_fonts),
        tex_expressions=tex_sink,
        embed_fonts=embed_fonts,
    )[0]


def export_canvas_playwright(
    canvas: Canvas,
    filename: str | os.PathLike[str],
    export_type: Literal["png", "pdf", "svg"] = "png",
    *,
    dpi: float = 200.0,
    katex: bool = True,
) -> None:
    """Export ``canvas`` to standalone ``.svg``, high-DPI ``.png``, or tight vector ``.pdf`` via Playwright."""
    fmt = str(export_type).strip().lower()
    if fmt not in ("png", "pdf", "svg"):
        raise ValueError(
            f"unexpected export type: {export_type!r}. supported Playwright export types are: png, pdf, svg"
        )
    out_path = os.fspath(filename)
    if fmt == "svg":
        svg_out = render_standalone_katex_svg(canvas, embed_fonts=True) if katex else canvas._svgDocument(embed_fonts=True)[0]
        with open(out_path, "w", encoding="utf-8") as f:
            f.write(svg_out)
        return

    raw_svg, used_fonts = canvas._svgDocument(embed_fonts=False)
    tex_sink: list[str] = []
    if katex:
        svg_markup = upgrade_svg_math_text(raw_svg, tex_sink=tex_sink)
        scan_markup_math_and_tips(svg_markup, tex_sink, include_tips=False)
    else:
        svg_markup = raw_svg

    has_tex = bool(katex and "data-sf-tex=" in svg_markup)
    font_css = encode_font_face_css(sorted(used_fonts))
    katex_css = build_katex_css(tex_sink) if has_tex else ""
    w_px = max(1.0, float(canvas.width))
    h_px = max(1.0, float(canvas.height))
    vw = max(1, int(math.ceil(w_px)))
    vh = max(1, int(math.ceil(h_px)))
    bg_val = getattr(canvas, "background", None)
    transparent_bg = bg_val is None or str(bg_val).strip().lower() in ("", "none", "transparent")

    page_css = (
        f"@page {{ size: {w_px:.2f}px {h_px:.2f}px; margin: 0; }}\n"
        f"html, body {{ margin: 0; padding: 0; width: {w_px:.2f}px; height: {h_px:.2f}px; "
        "overflow: hidden; background: transparent; "
        "-webkit-print-color-adjust: exact; print-color-adjust: exact; }\n"
        ".sf-pw-svg-host { display: block; width: 100%; height: 100%; line-height: 0; }\n"
        ".sf-pw-svg-host > svg { display: block; }\n"
        f"{font_css}\n{katex_css}\n{_FOREIGN_OBJECT_MATH_CSS}\n"
    )
    script_tag = f"<script>{load_katex_js()}</script>\n" if has_tex else ""
    html_doc = (
        "<!DOCTYPE html>\n"
        '<html lang="en"><head><meta charset="utf-8">\n'
        f"<style>{page_css}</style></head><body>\n"
        f'<div class="sf-pw-svg-host">{svg_markup}</div>\n'
        f"{script_tag}</body></html>\n"
    )

    scale = max(1.0, float(dpi) / 96.0) if fmt == "png" else 1.0
    with _chromium_browser() as browser:
        page = browser.new_page(viewport={"width": vw, "height": vh}, device_scale_factor=scale)
        page.set_content(html_doc, wait_until="load")
        if has_tex:
            page.evaluate(_HYDRATE_SVGS_JS)
        _wait_fonts_ready(page)
        if fmt == "png":
            page.locator(".sf-pw-svg-host > svg").screenshot(
                path=out_path,
                omit_background=transparent_bg,
            )
        else:
            page.emulate_media(media="print")
            page.pdf(
                path=out_path,
                width=f"{w_px:.2f}px",
                height=f"{h_px:.2f}px",
                print_background=not transparent_bg,
                margin={"top": "0px", "right": "0px", "bottom": "0px", "left": "0px"},
                prefer_css_page_size=True,
            )


def _infer_report_export_type(filename: str | os.PathLike[str], export_type: str | None) -> Literal["pdf", "png"]:
    """Resolve ``export_type`` (``'pdf'`` or ``'png'``), inferring from ``filename`` extension when ``None``."""
    if export_type is not None and str(export_type).strip().lower() != "auto":
        fmt = str(export_type).strip().lower()
        if fmt not in ("pdf", "png"):
            raise ValueError(f"unexpected report export type {export_type!r}; supported types are: 'pdf', 'png'")
        return fmt  # type: ignore[return-value]
    ext = Path(filename).suffix.lower().lstrip(".")
    if ext in ("pdf", "png"):
        return ext  # type: ignore[return-value]
    raise ValueError(
        f"could not infer export_type from filename {os.fspath(filename)!r}; pass export_type='pdf' or 'png'"
    )


def export_report_playwright(
    report: HtmlReport,
    filename: str | os.PathLike[str],
    export_type: Literal["pdf", "png"] | None = None,
    *,
    dpi: float = 192.0,
    paper_format: str = "A4",
    landscape: bool = False,
    all_tabs: bool = True,
) -> None:
    """Export an :class:`~svgflow.HtmlReport` to vector ``.pdf`` or full-page high-DPI ``.png`` via Playwright."""
    fmt = _infer_report_export_type(filename, export_type)
    out_path = os.fspath(filename)
    html_doc = report.toHtml(compress=False)
    scale = max(1.0, float(dpi) / 96.0) if fmt == "png" else 1.0

    hydrate_all_tabs_js = r"""
    (allTabs) => {
      var tabBtns = Array.from(document.querySelectorAll("#sf-tabs button"));
      if (tabBtns.length > 1) {
        for (var i = 0; i < tabBtns.length; i++) {
          tabBtns[i].click();
        }
        if (allTabs) {
          var tabbar = document.getElementById("sf-tabbar");
          if (tabbar) tabbar.style.display = "none";
          var views = Array.from(document.querySelectorAll("#sf-main > .sf-view"));
          for (var j = 0; j < views.length; j++) {
            views[j].hidden = false;
            views[j].removeAttribute("hidden");
            if (j > 0) {
              views[j].style.marginTop = "28px";
              views[j].style.paddingTop = "18px";
              views[j].style.borderTop = "2px solid var(--line)";
            }
            var tName = tabBtns[j] ? tabBtns[j].textContent : "";
            if (tName && tabBtns.length > 1) {
              var h = document.createElement("h2");
              h.className = "sf-sec-h1";
              h.textContent = tName;
              views[j].insertBefore(h, views[j].firstChild);
            }
            if (window.__sf && window.__sf.renderMath) window.__sf.renderMath(views[j]);
          }
        } else {
          tabBtns[0].click();
        }
      }
    }
    """

    with _chromium_browser() as browser:
        page = browser.new_page(viewport={"width": 1380, "height": 920}, device_scale_factor=scale)
        page.set_content(html_doc, wait_until="load")
        page.evaluate(hydrate_all_tabs_js, bool(all_tabs))
        _wait_fonts_ready(page)
        if fmt == "png":
            page.screenshot(path=out_path, full_page=True)
        else:
            page.emulate_media(media="print")
            page.pdf(
                path=out_path,
                format=paper_format,
                landscape=bool(landscape),
                print_background=True,
                margin={"top": "14mm", "right": "12mm", "bottom": "14mm", "left": "12mm"},
            )


def _resolve_slide_output_paths(
    filename: str | os.PathLike[str],
    count: int,
    ext: str,
) -> list[str]:
    """Build ``count`` per-slide output file paths from a file or directory target ``filename``."""
    raw_str = os.fspath(filename)
    p = Path(raw_str)
    width_digits = max(2, len(str(max(1, count))))
    is_dir_target = (
        p.is_dir()
        or raw_str.endswith(("/", "\\"))
        or p.suffix.lower() != f".{ext}"
    )
    if is_dir_target:
        p.mkdir(parents=True, exist_ok=True)
        return [os.fspath(p / f"slide_{i + 1:0{width_digits}d}.{ext}") for i in range(count)]
    if count <= 1:
        return [os.fspath(p)]
    stem = p.stem
    parent = p.parent
    return [os.fspath(parent / f"{stem}_{i + 1:0{width_digits}d}.{ext}") for i in range(count)]


def export_presentation_playwright(
    deck: Presentation,
    filename: str | os.PathLike[str],
    export_type: Literal["pdf", "png", "svg"] = "pdf",
    *,
    dpi: float = 192.0,
) -> list[str]:
    """Export ``deck`` to a multi-page vector ``.pdf``, per-slide high-DPI ``.png``s, or standalone KaTeX ``.svg``s."""
    fmt = str(export_type).strip().lower()
    if fmt not in ("pdf", "png", "svg"):
        raise ValueError(
            f"unexpected presentation export type {export_type!r}; Playwright supports 'pdf', 'png', 'svg'"
        )
    if not deck._slides:
        raise ValueError("the presentation has no slides; call addTitleSlide or addSlide first")

    if fmt == "svg":
        tex_sink: list[str] = []
        payload, fonts = deck._payload(False, tex_sink=tex_sink)
        slide_svgs = [str(item["s"]) for item in payload["slides"]]
        hydrated = hydrate_standalone_katex_svgs(
            slide_svgs,
            fonts=sorted(fonts),
            tex_expressions=tex_sink,
            embed_fonts=True,
        )
        paths = _resolve_slide_output_paths(filename, len(hydrated), "svg")
        for out_p, svg_txt in zip(paths, hydrated):
            with open(out_p, "w", encoding="utf-8") as f:
                f.write(svg_txt)
        return paths

    html_doc = deck.toHtml(compress=False)
    vw = max(1, int(round(float(deck.width))))
    vh = max(1, int(round(float(deck.height))))

    if fmt == "pdf":
        out_pdf = os.fspath(filename)
        with _chromium_browser() as browser:
            page = browser.new_page(viewport={"width": vw, "height": vh}, device_scale_factor=1.0)
            page.set_content(html_doc, wait_until="load")
            page.emulate_media(media="print")
            page.evaluate(
                """() => {
                  var frames = document.querySelectorAll(".sf-frame");
                  for (var i = 0; i < frames.length; i++) {
                    if (window.__sf && window.__sf.fitBoxes) window.__sf.fitBoxes(frames[i]);
                  }
                }"""
            )
            _wait_fonts_ready(page)
            page.pdf(
                path=out_pdf,
                print_background=True,
                prefer_css_page_size=True,
            )
        return [out_pdf]

    # Per-slide high-DPI PNG export
    scale = max(1.0, float(dpi) / 96.0)
    with _chromium_browser() as browser:
        page = browser.new_page(viewport={"width": vw, "height": vh}, device_scale_factor=scale)
        page.set_content(html_doc, wait_until="load")
        _wait_fonts_ready(page)
        n_slides = int(page.evaluate("() => document.querySelectorAll('.sf-slide').length"))
        paths = _resolve_slide_output_paths(filename, n_slides, "png")
        for idx, out_png in enumerate(paths):
            page.evaluate(
                """(slideIdx) => {
                  var sel = document.getElementById("sf-jump");
                  if (sel) {
                    sel.value = String(slideIdx);
                    sel.dispatchEvent(new Event("change"));
                  }
                }""",
                idx,
            )
            _wait_fonts_ready(page)
            page.locator(".sf-slide.sf-active .sf-frame").screenshot(path=out_png)
    return paths
