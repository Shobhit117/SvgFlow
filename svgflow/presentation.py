"""Single-file HTML & multi-page PDF slide decks (:class:`Presentation`)."""

from __future__ import annotations

from contextlib import contextmanager
import html
import os
import re
from subprocess import CalledProcessError, run
import tempfile
from typing import Any, Iterable, Iterator, Literal, Mapping, Sequence
from xml.sax.saxutils import escape as xml_escape

from ._html_runtime import build_html_page, svg_field
from ._palettes import Color, ExportBackend, ExportType, Number, SvgBackend
from .canvas import Canvas, font_face_css
from .external_figures import ExecutablePaths, tex2svg, uniquify_svg_ids
from .inkscape_fonts import inkscape_font_env
from .katex_bundle import (
    approx_math_plain_text,
    collect_math_tex,
    format_html_segments,
    has_math_tokens,
    measure_mixed_line_metrics,
    scan_markup_math_and_tips,
    split_math_tokens,
    upgrade_svg_math_text,
)
from .numbering import (
    BibEntry,
    NumberingMode,
    RefBook,
    SectionRecord,
    format_url_label,
    normalize_numbering_mode,
)
from .slide import (
    ASPECT_SIZES,
    SLIDE_THEMES,
    Slide,
    SlideAspect,
    SlideStyle,
    SlideThemeName,
    _blend_hex,
    _ellipsize_line,
    _resolve_style,
    _toc_line_width,
    normalize_slide_theme_name,
)
from .text_metrics import DEFAULT_FONT, FontInput, FontSpec, get_font, register_font, resolve_font, text_width, wrap_text

# --------------------------------------------------------------------------- #
# Single-file HTML presentation viewer
# --------------------------------------------------------------------------- #

_DECK_CSS = """
:root { --sf-font: system-ui, -apple-system, "Segoe UI", Roboto, Helvetica, Arial, sans-serif; --stage:#1e293b; --bar:#0f172a; --btn:#1e293b; --btn-hover:#273549; --btn-hover-line:#64748b; --fg:#f8fafc; --muted:#94a3b8; --line:#334155; --accent:#3b82f6; --accent-fg:#93c5fd; --accent-soft:rgba(59,130,246,.18); --accent-grid:rgba(59,130,246,.12); --bar-fs:rgba(15,23,42,.88); }
* { box-sizing: border-box; }
[hidden] { display: none !important; }
html, body { height: 100%; margin: 0; font-family: var(--sf-font); background: var(--stage); color: var(--fg); overflow: hidden; }
body { display: flex; flex-direction: column; }
.sf-stage { flex: 1; min-height: 0; display: flex; align-items: center; justify-content: center; padding: clamp(10px, 2vmin, 28px) clamp(12px, 2.5vmin, 36px); container-type: size; overflow: hidden; }
.sf-deck { width: 100%; height: 100%; display: flex; align-items: center; justify-content: center; }
.sf-slide { display: none; flex-direction: column; align-items: center; margin: 0; }
.sf-deck:not(.sf-grid) .sf-slide.sf-active { display: flex; width: 100%; max-width: calc((100vh - 86px) * var(--w) / var(--h)); }
@supports (width: 100cqw) {
  .sf-deck:not(.sf-grid) .sf-slide.sf-active { max-width: none; width: min(100cqw, calc(100cqh * var(--w) / var(--h))); }
}
.sf-frame { width: 100%; border-radius: 8px; overflow: hidden; box-shadow: 0 18px 42px rgba(0,0,0,.38); background: transparent; }
.sf-frame > svg { display: block; width: 100%; height: auto; }
.sf-frame svg .sf-toc-item { cursor: pointer; }
.sf-frame svg .sf-toc-item:hover rect.sf-toc-hit { fill: var(--accent); fill-opacity: .12; }
.sf-frame svg .sf-ref { cursor: pointer; text-decoration: underline; text-decoration-thickness: 1px; text-underline-offset: 2px; }
.sf-frame svg .sf-ref:hover { fill-opacity: .78; opacity: .78; }
.sf-frame svg .sf-cite { fill: var(--accent); color: var(--accent); cursor: pointer; }
.sf-frame svg foreignObject .sf-ref { color: var(--accent); font-weight: 550; }
.sf-frame svg a .sf-bib-link:hover { text-decoration: underline; fill-opacity: .8; }
.sf-caption { display: none; }

/* Overview thumbnail grid */
.sf-stage.sf-grid-stage { align-items: stretch; overflow-y: auto; container-type: normal; padding: 24px 32px; }
.sf-deck.sf-grid { height: auto; display: grid; gap: 20px; grid-template-columns: repeat(auto-fill, minmax(270px, 1fr)); align-content: start; }
.sf-deck.sf-grid .sf-slide { display: flex; cursor: pointer; padding: 8px; border-radius: 10px; border: 2px solid transparent; transition: transform .12s, border-color .12s, background .12s; }
.sf-deck.sf-grid .sf-slide:hover { transform: translateY(-2px); background: rgba(255,255,255,.05); }
.sf-deck.sf-grid .sf-slide.sf-active { border-color: var(--accent); background: var(--accent-grid); }
.sf-deck.sf-grid .sf-frame { box-shadow: 0 6px 16px rgba(0,0,0,.28); border-radius: 6px; pointer-events: none; }
.sf-deck.sf-grid .sf-caption { display: flex; gap: 8px; width: 100%; padding: 8px 2px 2px; font-size: .82rem; color: var(--fg); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.sf-deck.sf-grid .sf-num { color: var(--muted); font-weight: 600; flex-shrink: 0; }

/* Bottom HUD bar */
.sf-bar { height: 48px; flex-shrink: 0; display: flex; align-items: center; justify-content: center; gap: 8px; padding: 0 16px; background: var(--bar); border-top: 1px solid var(--line); user-select: none; transition: opacity .25s; }
.sf-bar button, .sf-bar select { font: inherit; font-size: .86rem; height: 32px; color: var(--fg); background: var(--btn); border: 1px solid var(--line); border-radius: 6px; cursor: pointer; }
.sf-bar button { padding: 0 11px; display: inline-flex; align-items: center; justify-content: center; gap: 5px; }
.sf-bar button:hover:not(:disabled), .sf-bar select:hover { border-color: var(--btn-hover-line); background: var(--btn-hover); }
.sf-bar button:disabled { opacity: .38; cursor: default; }
.sf-bar button[aria-pressed="true"] { border-color: var(--accent); color: var(--accent-fg); background: var(--accent-soft); }
.sf-bar select { padding: 0 10px; min-width: 13rem; max-width: min(26rem, 52vw); }
.sf-sep { width: 1px; height: 20px; background: var(--line); margin: 0 4px; }
.sf-progress { position: fixed; left: 0; bottom: 0; height: 2px; background: var(--accent); transition: width .18s ease; pointer-events: none; }

/* Clean-stage mode (H key): hides bottom chrome even in windowed screen sharing */
body.sf-clean .sf-bar { display: none !important; }
body.sf-clean .sf-stage:not(.sf-grid-stage) { padding: clamp(6px, 1.1vmin, 16px) clamp(8px, 1.4vmin, 20px); }
body.sf-clean .sf-deck:not(.sf-grid) .sf-slide.sf-active { max-width: calc((100vh - 20px) * var(--w) / var(--h)); }
@supports (width: 100cqw) {
  body.sf-clean .sf-deck:not(.sf-grid) .sf-slide.sf-active { max-width: none; width: min(100cqw, calc(100cqh * var(--w) / var(--h))); }
}

/* Laser pointer (L key or remote beam from Presenter Console) */
body.sf-laser-on .sf-deck:not(.sf-grid) .sf-frame,
body.sf-laser-on .sf-deck:not(.sf-grid) .sf-frame * { cursor: none !important; }
.sf-laser {
  position: fixed; left: 0; top: 0; width: 12px; height: 12px; border-radius: 50%;
  background: radial-gradient(circle, #ffffff 0%, #ff3b30 42%, #dc2626 100%);
  box-shadow: 0 0 8px 3px rgba(239, 68, 68, .88), 0 0 20px 7px rgba(220, 38, 38, .48);
  pointer-events: none; z-index: 9985; will-change: transform;
}

/* Keyboard shortcuts modal (? key) */
.sf-help {
  position: fixed; inset: 0; z-index: 9988; display: flex; align-items: center; justify-content: center;
  background: rgba(15, 23, 42, .72); backdrop-filter: blur(4px);
}
.sf-help-card {
  width: min(460px, calc(100vw - 32px)); background: var(--bar); border: 1px solid var(--line);
  border-radius: 12px; padding: 18px 22px; box-shadow: 0 20px 48px rgba(0, 0, 0, .5);
}
.sf-help-hdr { display: flex; justify-content: space-between; align-items: center; margin-bottom: 12px; font-weight: 650; font-size: 1rem; }
.sf-help-hdr button { font: inherit; background: none; border: none; color: var(--muted); cursor: pointer; font-size: 1.05rem; padding: 2px 6px; }
.sf-help-hdr button:hover { color: var(--fg); }
.sf-help-grid { display: grid; grid-template-columns: auto 1fr; gap: 7px 16px; font-size: .85rem; align-items: baseline; }
.sf-kbd { font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; font-size: .78rem; color: var(--accent-fg); background: var(--btn); border: 1px solid var(--line); border-radius: 5px; padding: 2px 7px; white-space: nowrap; }

/* Fullscreen polish */
:fullscreen .sf-stage { padding: 0; background: #000; }
:fullscreen .sf-frame { border-radius: 0; box-shadow: none; }
:fullscreen .sf-bar { position: fixed; bottom: 14px; left: 50%; transform: translateX(-50%); border: 1px solid var(--line); border-radius: 10px; background: var(--bar-fs); backdrop-filter: blur(6px); box-shadow: 0 8px 24px rgba(0,0,0,.45); }
:fullscreen.sf-idle { cursor: none; }
:fullscreen.sf-idle .sf-bar { opacity: 0; pointer-events: none; }

/* Browser Ctrl+P -> vector PDF */
@media print {
  html, body { height: auto; overflow: visible; background: #fff; }
  .sf-stage, .sf-deck { display: block; padding: 0; height: auto; overflow: visible; }
  .sf-bar, .sf-progress, .sf-caption, .sf-laser, .sf-help { display: none !important; }
  .sf-slide, .sf-deck:not(.sf-grid) .sf-slide.sf-active, .sf-deck.sf-grid .sf-slide {
    display: block !important; width: 100% !important; max-width: none !important;
    padding: 0 !important; border: none !important; break-after: page; page-break-after: always;
  }
  .sf-slide:last-child { break-after: auto; page-break-after: auto; }
  .sf-frame { border-radius: 0; box-shadow: none; }
}
"""

_DECK_JS = r"""
(function () {
  "use strict";
  var SF = window.__sf;
  var DATA = SF.data;
  var stage = document.getElementById("sf-stage");
  var deck = document.getElementById("sf-deck");
  var prevBtn = document.getElementById("sf-prev");
  var nextBtn = document.getElementById("sf-next");
  var jump = document.getElementById("sf-jump");
  var gridBtn = document.getElementById("sf-grid-btn");
  var zoomBtn = document.getElementById("sf-zoom-btn");
  var cpPngBtn = document.getElementById("sf-cppng-btn");
  var dlPngBtn = document.getElementById("sf-dlpng-btn");
  var dlBtn = document.getElementById("sf-dl-btn");
  var fsBtn = document.getElementById("sf-fs-btn");
  var prog = document.getElementById("sf-progress");
  var slides = DATA.slides, total = slides.length, cur = 0, gridOpen = false, idleTimer = null;
  var cleanMode = false, laserMode = false, laserPos = null;
  var pWin = null, pUi = null;
  var timerElapsedMs = 0, timerStartedAt = null, timerInterval = null;

  var PRESENTER_CSS = [
    ":root { --bg:#0b1120; --panel:#111827; --card:#1e293b; --line:#334155; --fg:#f8fafc; --muted:#94a3b8; --accent:#3b82f6; }",
    "* { box-sizing: border-box; }",
    "[hidden] { display: none !important; }",
    "html, body { height: 100%; margin: 0; font-family: var(--sf-font, system-ui, -apple-system, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif); background: var(--bg); color: var(--fg); overflow: hidden; }",
    "body { display: flex; flex-direction: column; }",
    ".sfp-top { height: 52px; flex-shrink: 0; display: flex; align-items: center; justify-content: space-between; gap: 10px; padding: 0 16px; background: var(--panel); border-bottom: 1px solid var(--line); user-select: none; }",
    ".sfp-grp { display: flex; align-items: center; gap: 7px; }",
    ".sfp-timer { font-size: 1.25rem; font-weight: 700; font-variant-numeric: tabular-nums; letter-spacing: .02em; min-width: 4.4rem; }",
    ".sfp-clock { font-size: .84rem; color: var(--muted); font-variant-numeric: tabular-nums; margin-left: 4px; }",
    ".sfp-top button, .sfp-top select, .sfp-notes-hdr button { font: inherit; font-size: .82rem; height: 30px; padding: 0 10px; color: var(--fg); background: var(--card); border: 1px solid var(--line); border-radius: 6px; cursor: pointer; display: inline-flex; align-items: center; justify-content: center; gap: 5px; white-space: nowrap; }",
    ".sfp-top button:hover:not(:disabled), .sfp-top select:hover, .sfp-notes-hdr button:hover { background: #273549; border-color: #64748b; }",
    ".sfp-top button:disabled { opacity: .38; cursor: default; }",
    ".sfp-top button[aria-pressed='true'] { border-color: #ef4444; color: #fecaca; background: rgba(239,68,68,.2); }",
    ".sfp-top button.sfp-clean-on { border-color: var(--accent); color: #bfdbfe; background: rgba(59,130,246,.2); }",
    ".sfp-top select { max-width: 18rem; }",
    ".sfp-main { flex: 1; min-height: 0; display: grid; grid-template-columns: 1.28fr 1fr; gap: 14px; padding: 14px 16px; }",
    ".sfp-left { min-height: 0; display: flex; flex-direction: column; gap: 12px; }",
    ".sfp-cur-card { flex: 1; min-height: 0; display: flex; flex-direction: column; background: var(--panel); border: 1px solid var(--line); border-radius: 10px; padding: 10px 12px; }",
    ".sfp-lbl-row { display: flex; justify-content: space-between; align-items: center; font-size: .74rem; font-weight: 650; text-transform: uppercase; letter-spacing: .05em; color: var(--muted); margin-bottom: 8px; user-select: none; }",
    ".sfp-hint { font-weight: 400; text-transform: none; letter-spacing: 0; color: #64748b; }",
    ".sfp-cur-stage { flex: 1; min-height: 0; display: flex; align-items: center; justify-content: center; container-type: size; overflow: hidden; }",
    ".sfp-svg-wrap { position: relative; width: min(100cqw, calc(100cqh * var(--w, 16) / var(--h, 9))); border-radius: 6px; overflow: hidden; box-shadow: 0 8px 24px rgba(0,0,0,.4); cursor: crosshair; user-select: none; touch-action: none; }",
    ".sfp-svg-wrap > div > svg, .sfp-svg-wrap > svg { display: block; width: 100%; height: auto; pointer-events: none; }",
    ".sfp-laser { position: absolute; left: 0; top: 0; width: 10px; height: 10px; border-radius: 50%; background: radial-gradient(circle, #fff 0%, #ff3b30 45%, #dc2626 100%); box-shadow: 0 0 7px 2px rgba(239,68,68,.9); pointer-events: none; transform: translate(-50%, -50%); }",
    ".sfp-next-card { height: 148px; flex-shrink: 0; display: flex; align-items: center; gap: 14px; background: var(--panel); border: 1px solid var(--line); border-radius: 10px; padding: 10px 12px; }",
    ".sfp-next-thumb { height: 124px; aspect-ratio: var(--w, 16) / var(--h, 9); border-radius: 5px; overflow: hidden; background: #0f172a; border: 1px solid var(--line); display: flex; align-items: center; justify-content: center; flex-shrink: 0; }",
    ".sfp-next-thumb > svg { display: block; width: 100%; height: auto; pointer-events: none; }",
    ".katex svg { display: block; position: absolute; width: 100%; height: inherit; max-width: none; max-height: none; pointer-events: none; }",
    ".sfp-next-meta { min-width: 0; display: flex; flex-direction: column; gap: 4px; }",
    ".sfp-next-title { font-size: .92rem; font-weight: 600; color: var(--fg); overflow: hidden; text-overflow: ellipsis; }",
    ".sfp-end { font-size: .82rem; color: var(--muted); font-style: italic; }",
    ".sfp-notes-card { min-height: 0; display: flex; flex-direction: column; background: var(--panel); border: 1px solid var(--line); border-radius: 10px; padding: 12px 16px; }",
    ".sfp-notes-hdr { display: flex; justify-content: space-between; align-items: center; gap: 8px; padding-bottom: 10px; border-bottom: 1px solid var(--line); margin-bottom: 10px; user-select: none; }",
    ".sfp-notes-hdr button { height: 26px; padding: 0 8px; font-size: .76rem; }",
    ".sfp-notes-sub { font-size: .85rem; font-weight: 600; color: #cbd5e1; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }",
    ".sfp-notes-body { flex: 1; min-height: 0; overflow-y: auto; font-size: 1.08rem; line-height: 1.6; color: #f1f5f9; white-space: pre-wrap; word-break: break-word; padding-right: 4px; }",
    ".sfp-notes-empty { color: #64748b; font-style: italic; }"
  ].join("\n");

  function el(tag, cls, text) {
    var e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text !== undefined) e.textContent = text;
    return e;
  }

  function slideBaseName(idx) {
    var s = slides[idx]; if (!s) return "slide";
    return ["slide", String(idx + 1)].concat(s.t ? [s.t] : []).join("_").replace(/[^\w.-]+/g, "_").replace(/^_+|_+$/g, "") || "slide";
  }

  function slideTitle(idx) {
    var s = slides[idx]; if (!s) return "Slide";
    return "Slide " + (idx + 1) + (s.t ? " \u00b7 " + s.t : "");
  }

  // Run fn(svg) with a slide's markup, decoding it first when compressed.
  function withSlideSvg(idx, fn) {
    var s = slides[idx]; if (!s) return;
    SF.withSvgs([s], function (svgs) { fn(svgs[0]); });
  }

  var cards = slides.map(function (s, i) {
    var art = el("article", "sf-slide");
    art.style.setProperty("--w", s.w);
    art.style.setProperty("--h", s.h);
    art.dataset.index = String(i);
    var frame = el("div", "sf-frame");
    art._frame = frame;
    frame.addEventListener("dblclick", function (e) {
      if (gridOpen || typeof s.s !== "string") return;
      if (e.target && e.target.closest && e.target.closest(".sf-leg-hit")) return;
      var svgEl = frame.querySelector("svg");
      var focus = svgEl ? SF.focusBoxFromEvent(svgEl, e) : null;
      SF.openLightbox(s.s, slideTitle(i), focus, slideBaseName(i));
    });
    var cap = el("div", "sf-caption");
    var capTtl = el("span");
    SF.setRichText(capTtl, s.t || "Slide " + (i + 1));
    cap.append(el("span", "sf-num", (i + 1) + "."), capTtl);
    art.append(frame, cap);
    art.addEventListener("click", function () {
      if (gridOpen) { setGrid(false); go(i); }
    });
    deck.appendChild(art);

    var optTitle = s.pt || s.t;
    var label = (i + 1) + " / " + total + (optTitle ? " \u00b7 " + optTitle : "");
    jump.appendChild(new Option(label, String(i)));
    return art;
  });

  // ---- Clean-stage toggle (H), Laser Pointer (L), and Shortcut Help (?) ----
  var laserEl = el("div", "sf-laser");
  laserEl.hidden = true;
  document.body.appendChild(laserEl);

  var helpEl = el("div", "sf-help");
  helpEl.hidden = true;
  (function buildHelp() {
    var card = el("div", "sf-help-card");
    var hdr = el("div", "sf-help-hdr");
    var closeB = el("button", null, "\u2715"); closeB.type = "button"; closeB.title = "Close (?)";
    closeB.addEventListener("click", function () { helpEl.hidden = true; });
    hdr.append(el("span", null, "Presentation Shortcuts"), closeB);
    var grid = el("div", "sf-help-grid");
    [
      ["\u2190 / \u2192 / Space", "Previous / next slide"],
      ["1\u20139 + Enter", "Jump directly to slide number"],
      ["Home / End", "First / last slide"],
      ["P", "Open private Presenter Console (notes, timer, next slide)"],
      ["H", "Hide / show bottom control bar (clean window share)"],
      ["L", "Toggle red laser pointer"],
      ["G", "Toggle slide overview grid"],
      ["Z", "Expand active slide in pan/zoom lightbox"],
      ["F", "Toggle fullscreen"],
      ["?", "Toggle this shortcuts guide"]
    ].forEach(function (pair) {
      grid.append(el("span", "sf-kbd", pair[0]), el("span", null, pair[1]));
    });
    card.append(hdr, grid);
    helpEl.appendChild(card);
    helpEl.addEventListener("click", function (e) { if (e.target === helpEl) helpEl.hidden = true; });
    document.body.appendChild(helpEl);
  })();

  function setCleanMode(on) {
    cleanMode = !!on;
    document.body.classList.toggle("sf-clean", cleanMode);
    if (pUi && pUi.cleanBtn) {
      pUi.cleanBtn.classList.toggle("sfp-clean-on", cleanMode);
      pUi.cleanBtn.textContent = cleanMode ? "Bar: Hidden (H)" : "Hide Bar (H)";
    }
    requestAnimationFrame(renderLaserSpot);
  }

  function setLaserMode(on) {
    laserMode = !!on;
    document.body.classList.toggle("sf-laser-on", laserMode);
    if (!laserMode) hideLaserSpot();
    if (pUi && pUi.laserBtn) pUi.laserBtn.setAttribute("aria-pressed", String(laserMode));
  }

  function renderLaserSpot() {
    if (!laserPos || gridOpen || !cards[cur]) {
      laserEl.hidden = true;
      if (pUi && pUi.laserDot) pUi.laserDot.hidden = true;
      return;
    }
    var frame = cards[cur]._frame;
    var rect = frame.getBoundingClientRect();
    if (rect.width <= 0 || rect.height <= 0) {
      laserEl.hidden = true;
      return;
    }
    var px = rect.left + laserPos.u * rect.width;
    var py = rect.top + laserPos.v * rect.height;
    laserEl.style.transform = "translate3d(" + px.toFixed(1) + "px," + py.toFixed(1) + "px,0) translate(-50%,-50%)";
    laserEl.hidden = false;
    if (pUi && pUi.laserDot) {
      pUi.laserDot.style.left = (laserPos.u * 100).toFixed(2) + "%";
      pUi.laserDot.style.top = (laserPos.v * 100).toFixed(2) + "%";
      pUi.laserDot.hidden = false;
    }
  }

  function updateLaserUV(u, v) {
    if (u < 0 || u > 1 || v < 0 || v > 1 || gridOpen) {
      hideLaserSpot();
      return;
    }
    laserPos = { u: u, v: v };
    renderLaserSpot();
  }

  function hideLaserSpot() {
    laserPos = null;
    laserEl.hidden = true;
    if (pUi && pUi.laserDot) pUi.laserDot.hidden = true;
  }

  stage.addEventListener("pointermove", function (e) {
    if (!laserMode || gridOpen || !cards[cur]) return;
    var rect = cards[cur]._frame.getBoundingClientRect();
    if (rect.width <= 0 || rect.height <= 0) return;
    var u = (e.clientX - rect.left) / rect.width;
    var v = (e.clientY - rect.top) / rect.height;
    updateLaserUV(u, v);
  }, { passive: true });
  stage.addEventListener("pointerleave", function () { if (laserMode) hideLaserSpot(); });
  window.addEventListener("resize", function () { if (laserPos) renderLaserSpot(); });

  // ---- Private Detached Presenter Console (P key) --------------------------
  function formatDuration(ms) {
    var sec = Math.max(0, Math.floor(ms / 1000));
    var h = Math.floor(sec / 3600), m = Math.floor((sec % 3600) / 60), s = sec % 60;
    var mm = (m < 10 ? "0" : "") + m, ss = (s < 10 ? "0" : "") + s;
    return h > 0 ? (h + ":" + mm + ":" + ss) : (mm + ":" + ss);
  }

  function currentElapsedMs() {
    return timerElapsedMs + (timerStartedAt !== null ? (Date.now() - timerStartedAt) : 0);
  }

  function tickPresenterClock() {
    if (!pUi || !pWin || pWin.closed) return;
    pUi.timerOut.textContent = formatDuration(currentElapsedMs());
    pUi.clockOut.textContent = new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  }

  function toggleTimerPause() {
    if (timerStartedAt !== null) {
      timerElapsedMs += Date.now() - timerStartedAt;
      timerStartedAt = null;
    } else {
      timerStartedAt = Date.now();
    }
    if (pUi && pUi.pauseBtn) pUi.pauseBtn.textContent = timerStartedAt !== null ? "\u23f8" : "\u25b6";
    tickPresenterClock();
  }

  function resetTimer() {
    timerElapsedMs = 0;
    if (timerStartedAt !== null) timerStartedAt = Date.now();
    tickPresenterClock();
  }

  function syncPresenter() {
    if (!pUi || !pWin || pWin.closed) return;
    var s = slides[cur];
    if (!s) return;
    pUi.jump.value = String(cur);
    pUi.prevBtn.disabled = cur <= 0;
    pUi.nextBtn.disabled = cur >= total - 1;
    pUi.curHdr.textContent = "Current \u00b7 Slide " + (cur + 1) + " / " + total;
    SF.setRichText(pUi.notesTitle, s.t || ("Slide " + (cur + 1)), pWin.document);

    var noteText = s.n || "";
    if (s.nh) {
      pUi.notesBody.innerHTML = s.nh;
      SF.renderMath(pUi.notesBody);
    } else {
      pUi.notesBody.textContent = noteText || "No speaker notes for this slide.";
    }
    pUi.notesBody.classList.toggle("sfp-notes-empty", !noteText);

    pUi.curWrap.style.setProperty("--w", String(s.w));
    pUi.curWrap.style.setProperty("--h", String(s.h));
    var syncIdx = cur;
    withSlideSvg(syncIdx, function (svg) {
      if (!pUi || cur !== syncIdx) return;
      pUi.curSvgBox.innerHTML = svg;
      SF.renderMath(pUi.curSvgBox);
    });

    if (cur + 1 < total) {
      var nxt = slides[cur + 1];
      pUi.nextThumb.hidden = false;
      pUi.nextThumb.style.setProperty("--w", String(nxt.w));
      pUi.nextThumb.style.setProperty("--h", String(nxt.h));
      SF.setRichText(pUi.nextTitle, (cur + 2) + ". " + (nxt.t || ("Slide " + (cur + 2))), pWin.document);
      pUi.nextEnd.hidden = true;
      var nxtIdx = cur + 1;
      withSlideSvg(nxtIdx, function (svg) {
        if (!pUi || cur + 1 !== nxtIdx) return;
        pUi.nextThumb.innerHTML = svg;
        SF.renderMath(pUi.nextThumb);
      });
    } else {
      pUi.nextThumb.hidden = true;
      pUi.nextThumb.replaceChildren();
      pUi.nextTitle.textContent = "";
      pUi.nextEnd.hidden = false;
    }
  }

  function openPresenter() {
    if (pWin && !pWin.closed) {
      pWin.focus();
      syncPresenter();
      return;
    }
    var w = window.open("", "sf_presenter", "popup,width=1060,height=700");
    if (!w) return;
    pWin = w;
    if (timerStartedAt === null && timerElapsedMs === 0) timerStartedAt = Date.now();

    var d = w.document;
    d.open();
    d.write("<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'></head><body></body></html>");
    d.close();
    d.title = (DATA.title || "Presentation") + " \u00b7 Presenter Console";

    function pel(tag, cls, text) {
      var e = d.createElement(tag);
      if (cls) e.className = cls;
      if (text !== undefined) e.textContent = text;
      return e;
    }

    var st = pel("style", null, PRESENTER_CSS);
    d.head.appendChild(st);
    var compRoot = getComputedStyle(document.documentElement);
    var rootFont = compRoot.getPropertyValue("--sf-font").trim();
    if (rootFont) d.documentElement.style.setProperty("--sf-font", rootFont);
    var rootAccent = compRoot.getPropertyValue("--accent").trim();
    if (rootAccent) d.documentElement.style.setProperty("--accent", rootAccent);
    var srcFonts = document.getElementById("sf-fonts");
    if (srcFonts && srcFonts.textContent.trim()) {
      d.head.appendChild(pel("style", null, srcFonts.textContent));
    }
    var srcKatex = document.getElementById("sf-katex-css");
    if (srcKatex && srcKatex.textContent.trim()) {
      d.head.appendChild(pel("style", null, srcKatex.textContent));
    }

    var top = pel("header", "sfp-top");
    var leftGrp = pel("div", "sfp-grp");
    var timerOut = pel("span", "sfp-timer", "00:00");
    var pauseBtn = pel("button", null, timerStartedAt !== null ? "\u23f8" : "\u25b6");
    pauseBtn.type = "button"; pauseBtn.title = "Pause / resume timer (T)";
    var resetBtn = pel("button", null, "\u21ba");
    resetBtn.type = "button"; resetBtn.title = "Reset timer (R)";
    var clockOut = pel("span", "sfp-clock", "");
    leftGrp.append(timerOut, pauseBtn, resetBtn, clockOut);

    var midGrp = pel("div", "sfp-grp");
    var pPrev = pel("button", null, "\u2039 Prev"); pPrev.type = "button";
    var pJump = pel("select");
    slides.forEach(function (sl, idx) {
      var pOpt = sl.pt || sl.t;
      pJump.appendChild(new w.Option((idx + 1) + " / " + total + (pOpt ? " \u00b7 " + pOpt : ""), String(idx)));
    });
    var pNext = pel("button", null, "Next \u203a"); pNext.type = "button";
    midGrp.append(pPrev, pJump, pNext);

    var rightGrp = pel("div", "sfp-grp");
    var laserBtn = pel("button", null, "\u25cf Laser (L)");
    laserBtn.type = "button"; laserBtn.setAttribute("aria-pressed", String(laserMode));
    laserBtn.title = "Toggle continuous laser pointer (or drag on slide below)";
    var cleanBtn = pel("button", cleanMode ? "sfp-clean-on" : "", cleanMode ? "Bar: Hidden (H)" : "Hide Bar (H)");
    cleanBtn.type = "button"; cleanBtn.title = "Hide/show bottom bar on audience window (H)";
    rightGrp.append(laserBtn, cleanBtn);
    top.append(leftGrp, midGrp, rightGrp);

    var main = pel("main", "sfp-main");
    var leftCol = pel("div", "sfp-left");
    var curCard = pel("section", "sfp-cur-card");
    var curLblRow = pel("div", "sfp-lbl-row");
    var curHdr = pel("span", null, "Current");
    var curHint = pel("span", "sfp-hint", "Hold-drag (or press L) to beam laser to audience");
    curLblRow.append(curHdr, curHint);
    var curStage = pel("div", "sfp-cur-stage");
    var curWrap = pel("div", "sfp-svg-wrap");
    var curSvgBox = pel("div");
    var pLaserDot = pel("div", "sfp-laser");
    pLaserDot.hidden = true;
    curWrap.append(curSvgBox, pLaserDot);
    curStage.appendChild(curWrap);
    curCard.append(curLblRow, curStage);

    var nextCard = pel("section", "sfp-next-card");
    var nextThumb = pel("div", "sfp-next-thumb");
    var nextMeta = pel("div", "sfp-next-meta");
    var nextLbl = pel("div", "sfp-lbl-row", "Up Next");
    nextLbl.style.marginBottom = "2px";
    var nextTitle = pel("div", "sfp-next-title", "");
    var nextEnd = pel("div", "sfp-end", "End of presentation");
    nextEnd.hidden = true;
    nextMeta.append(nextLbl, nextTitle, nextEnd);
    nextCard.append(nextThumb, nextMeta);
    leftCol.append(curCard, nextCard);

    var notesCard = pel("section", "sfp-notes-card");
    var notesHdr = pel("div", "sfp-notes-hdr");
    var notesTitle = pel("div", "sfp-notes-sub", "");
    var fontGrp = pel("div", "sfp-grp");
    var fontDec = pel("button", null, "A\u2212"); fontDec.type = "button"; fontDec.title = "Smaller notes text";
    var fontInc = pel("button", null, "A+"); fontInc.type = "button"; fontInc.title = "Larger notes text";
    fontGrp.append(fontDec, fontInc);
    notesHdr.append(notesTitle, fontGrp);
    var notesBody = pel("div", "sfp-notes-body", "");
    notesCard.append(notesHdr, notesBody);

    main.append(leftCol, notesCard);
    d.body.append(top, main);

    var noteSizeRem = 1.08;
    fontDec.addEventListener("click", function () {
      noteSizeRem = Math.max(0.8, Math.round((noteSizeRem - 0.12) * 100) / 100);
      notesBody.style.fontSize = noteSizeRem + "rem";
    });
    fontInc.addEventListener("click", function () {
      noteSizeRem = Math.min(1.9, Math.round((noteSizeRem + 0.12) * 100) / 100);
      notesBody.style.fontSize = noteSizeRem + "rem";
    });

    pauseBtn.addEventListener("click", toggleTimerPause);
    resetBtn.addEventListener("click", resetTimer);
    pPrev.addEventListener("click", function () { setGrid(false); go(cur - 1); });
    pNext.addEventListener("click", function () { setGrid(false); go(cur + 1); });
    pJump.addEventListener("change", function () { setGrid(false); go(parseInt(pJump.value, 10) || 0); pJump.blur(); });
    laserBtn.addEventListener("click", function () { setLaserMode(!laserMode); });
    cleanBtn.addEventListener("click", function () { setCleanMode(!cleanMode); });

    // Remote laser pointer: works either while laserMode is ON or while holding mouse drag
    var pPointing = false;
    function beamFromEvent(ev) {
      var r = curWrap.getBoundingClientRect();
      if (r.width <= 0 || r.height <= 0) return;
      updateLaserUV((ev.clientX - r.left) / r.width, (ev.clientY - r.top) / r.height);
    }
    curWrap.addEventListener("pointerdown", function (ev) {
      if (ev.button !== 0) return;
      pPointing = true;
      if (curWrap.setPointerCapture) { try { curWrap.setPointerCapture(ev.pointerId); } catch (err) {} }
      beamFromEvent(ev);
    });
    curWrap.addEventListener("pointermove", function (ev) {
      if (pPointing || laserMode) beamFromEvent(ev);
    });
    function stopBeam() {
      if (pPointing) {
        pPointing = false;
        if (!laserMode) hideLaserSpot();
      }
    }
    curWrap.addEventListener("pointerup", stopBeam);
    curWrap.addEventListener("pointercancel", stopBeam);
    curWrap.addEventListener("pointerleave", function () { if (!pPointing && laserMode) hideLaserSpot(); });

    d.addEventListener("keydown", function (e) {
      if (e.ctrlKey || e.altKey || e.metaKey) return;
      var tag = e.target && e.target.tagName;
      if (tag === "SELECT" || tag === "INPUT" || tag === "TEXTAREA") return;
      if (e.key === "ArrowRight" || e.key === "ArrowDown" || e.key === "PageDown" || e.key === " ") {
        e.preventDefault(); setGrid(false); go(cur + 1);
      } else if (e.key === "ArrowLeft" || e.key === "ArrowUp" || e.key === "PageUp" || e.key === "Backspace") {
        e.preventDefault(); setGrid(false); go(cur - 1);
      } else if (e.key === "Home") {
        e.preventDefault(); setGrid(false); go(0);
      } else if (e.key === "End") {
        e.preventDefault(); setGrid(false); go(total - 1);
      } else if (e.key === "l" || e.key === "L") {
        e.preventDefault(); setLaserMode(!laserMode);
      } else if (e.key === "h" || e.key === "H") {
        e.preventDefault(); setCleanMode(!cleanMode);
      } else if (e.key === "t" || e.key === "T") {
        e.preventDefault(); toggleTimerPause();
      } else if (e.key === "r" || e.key === "R") {
        e.preventDefault(); resetTimer();
      }
    });

    w.addEventListener("pagehide", function () {
      if (!laserMode) hideLaserSpot();
      pUi = null;
    });

    pUi = {
      timerOut: timerOut,
      clockOut: clockOut,
      pauseBtn: pauseBtn,
      jump: pJump,
      prevBtn: pPrev,
      nextBtn: pNext,
      laserBtn: laserBtn,
      cleanBtn: cleanBtn,
      curHdr: curHdr,
      curWrap: curWrap,
      curSvgBox: curSvgBox,
      laserDot: pLaserDot,
      nextThumb: nextThumb,
      nextTitle: nextTitle,
      nextEnd: nextEnd,
      notesTitle: notesTitle,
      notesBody: notesBody
    };

    clearInterval(timerInterval);
    timerInterval = setInterval(tickPresenterClock, 500);
    tickPresenterClock();
    syncPresenter();
  }

  window.addEventListener("pagehide", function () {
    if (pWin && !pWin.closed) pWin.close();
  });

  function setGrid(open) {
    gridOpen = !!open;
    if (gridOpen) hideLaserSpot();
    deck.classList.toggle("sf-grid", gridOpen);
    stage.classList.toggle("sf-grid-stage", gridOpen);
    gridBtn.setAttribute("aria-pressed", String(gridOpen));
    if (gridOpen) {
      cards.forEach(function (c) { if (c._frame && SF.fitBoxes) SF.fitBoxes(c._frame); });
      if (cards[cur]) cards[cur].scrollIntoView({ block: "nearest" });
    } else if (cards[cur] && cards[cur]._frame && SF.fitBoxes) {
      SF.fitBoxes(cards[cur]._frame);
    }
  }

  function writeHash() {
    var h = "#slide=" + (cur + 1);
    try { history.replaceState(null, "", h); } catch (e) {}
  }

  function go(index) {
    if (!total) return;
    cur = Math.max(0, Math.min(total - 1, index));
    cards.forEach(function (c, i) { c.classList.toggle("sf-active", i === cur); });
    if (cards[cur] && cards[cur]._frame && SF.fitBoxes) SF.fitBoxes(cards[cur]._frame);
    jump.value = String(cur);
    prevBtn.disabled = cur <= 0;
    nextBtn.disabled = cur >= total - 1;
    prog.style.width = ((cur + 1) / total * 100).toFixed(2) + "%";
    writeHash();
    syncPresenter();
    if (laserPos) renderLaserSpot();
  }

  function openCurrentZoom() {
    var idx = cur;
    withSlideSvg(idx, function (svg) { SF.openLightbox(svg, slideTitle(idx), null, slideBaseName(idx)); });
  }

  function toggleFullscreen() {
    if (!document.fullscreenElement) {
      if (document.documentElement.requestFullscreen) document.documentElement.requestFullscreen().catch(function () {});
    } else if (document.exitFullscreen) {
      document.exitFullscreen().catch(function () {});
    }
  }

  function bumpActivity() {
    document.documentElement.classList.remove("sf-idle");
    clearTimeout(idleTimer);
    if (document.fullscreenElement) {
      idleTimer = setTimeout(function () { document.documentElement.classList.add("sf-idle"); }, 2400);
    }
  }

  prevBtn.addEventListener("click", function () { setGrid(false); go(cur - 1); });
  nextBtn.addEventListener("click", function () { setGrid(false); go(cur + 1); });
  jump.addEventListener("change", function () { setGrid(false); go(parseInt(jump.value, 10) || 0); jump.blur(); });
  gridBtn.addEventListener("click", function () { setGrid(!gridOpen); });
  zoomBtn.addEventListener("click", openCurrentZoom);
  cpPngBtn.addEventListener("click", function () { var i = cur; withSlideSvg(i, function (svg) { SF.copyPng(svg, slideBaseName(i), cpPngBtn); }); });
  dlPngBtn.addEventListener("click", function () { var i = cur; withSlideSvg(i, function (svg) { SF.downloadPng(svg, slideBaseName(i), dlPngBtn); }); });
  dlBtn.addEventListener("click", function () { var i = cur; withSlideSvg(i, function (svg) { SF.downloadSvg(svg, slideBaseName(i)); }); });
  fsBtn.addEventListener("click", toggleFullscreen);
  document.addEventListener("fullscreenchange", bumpActivity);
  document.addEventListener("mousemove", bumpActivity);

  var numBuf = "", numTimer = null;
  function clearNumBuf() {
    numBuf = "";
    clearTimeout(numTimer);
    numTimer = null;
  }

  document.addEventListener("keydown", function (e) {
    bumpActivity();
    if (SF.isLightboxOpen()) return;
    if (e.ctrlKey || e.altKey || e.metaKey) return;
    var tag = e.target && e.target.tagName;
    if (tag === "SELECT" || tag === "INPUT" || tag === "TEXTAREA") return;
    if (e.key >= "0" && e.key <= "9") {
      if (numBuf.length < 4 && (numBuf.length > 0 || e.key !== "0")) {
        e.preventDefault();
        numBuf += e.key;
        clearTimeout(numTimer);
        numTimer = setTimeout(clearNumBuf, 1800);
        return;
      }
    }
    if (e.key === "Enter" && numBuf) {
      e.preventDefault();
      var targetNum = parseInt(numBuf, 10);
      clearNumBuf();
      if (!isNaN(targetNum) && targetNum >= 1) {
        setGrid(false);
        go(targetNum - 1);
      }
      return;
    }
    if (e.key === "Escape" && numBuf) {
      e.preventDefault();
      clearNumBuf();
      return;
    }
    if (e.key === "Backspace" && numBuf) {
      e.preventDefault();
      numBuf = numBuf.slice(0, -1);
      if (!numBuf) clearNumBuf();
      return;
    }
    clearNumBuf();
    if (e.key === "?") {
      e.preventDefault();
      helpEl.hidden = !helpEl.hidden;
      return;
    }
    if (e.key === "Escape" && !helpEl.hidden) {
      e.preventDefault();
      helpEl.hidden = true;
      return;
    }
    if (e.key === "ArrowRight" || e.key === "ArrowDown" || e.key === "PageDown" || e.key === " ") {
      e.preventDefault(); setGrid(false); go(cur + 1);
    } else if (e.key === "ArrowLeft" || e.key === "ArrowUp" || e.key === "PageUp" || e.key === "Backspace") {
      e.preventDefault(); setGrid(false); go(cur - 1);
    } else if (e.key === "Home") {
      e.preventDefault(); setGrid(false); go(0);
    } else if (e.key === "End") {
      e.preventDefault(); setGrid(false); go(total - 1);
    } else if (e.key === "g" || e.key === "G") {
      e.preventDefault(); setGrid(!gridOpen);
    } else if (e.key === "z" || e.key === "Z") {
      e.preventDefault(); openCurrentZoom();
    } else if (e.key === "p" || e.key === "P") {
      e.preventDefault(); openPresenter();
    } else if (e.key === "h" || e.key === "H") {
      e.preventDefault(); setCleanMode(!cleanMode);
    } else if (e.key === "l" || e.key === "L") {
      e.preventDefault(); setLaserMode(!laserMode);
    } else if (e.key === "Escape" && laserMode) {
      e.preventDefault(); setLaserMode(false);
    } else if (e.key === "Escape" && gridOpen) {
      e.preventDefault(); setGrid(false);
    } else if (e.key === "f" || e.key === "F") {
      e.preventDefault(); toggleFullscreen();
    }
  });

  var touchX = null, touchY = null;
  stage.addEventListener("click", function (e) {
    if (gridOpen || laserMode || SF.isLightboxOpen()) return;
    var link = e.target && e.target.closest && e.target.closest("[data-sf-goto]");
    if (!link) return;
    var idx = parseInt(link.getAttribute("data-sf-goto"), 10);
    if (!isNaN(idx) && idx >= 0 && idx < total) {
      e.preventDefault();
      e.stopPropagation();
      go(idx);
    }
  });
  stage.addEventListener("touchstart", function (e) {
    if (e.touches.length === 1) { touchX = e.touches[0].clientX; touchY = e.touches[0].clientY; }
  }, { passive: true });
  stage.addEventListener("touchend", function (e) {
    if (touchX === null || gridOpen) return;
    var dx = e.changedTouches[0].clientX - touchX, dy = e.changedTouches[0].clientY - touchY;
    touchX = touchY = null;
    if (Math.abs(dx) > 50 && Math.abs(dx) > Math.abs(dy) * 1.5) go(cur + (dx < 0 ? 1 : -1));
  }, { passive: true });

  function readHash() {
    var n = parseInt(new URLSearchParams(location.hash.slice(1)).get("slide"), 10);
    return (!isNaN(n) && n >= 1) ? n - 1 : 0;
  }
  window.addEventListener("hashchange", function () { go(readHash()); });
  var first = readHash();
  go(first);
  // Fill slide frames, starting with the slide being shown. Plain decks fill
  // synchronously; compressed decks decode each slide in the background.
  var order = [];
  for (var k = 0; k < total; k++) order.push((Math.min(first, total - 1) + k) % total);
  order.forEach(function (idx) {
    var frame = cards[idx]._frame;
    SF.withSvgs([slides[idx]], function (svgs) { frame.innerHTML = svgs[0]; SF.renderMath(frame); }, function (err) {
      frame.textContent = "Could not load slide: " + (err && err.message || err);
    });
  });
})();
"""

_DECK_BODY = (
    '<main class="sf-stage" id="sf-stage"><div class="sf-deck" id="sf-deck"></div></main>\n'
    '<nav class="sf-bar" id="sf-bar" aria-label="Slide controls">'
    '<button type="button" id="sf-prev" title="Previous slide (\u2190)">\u2039</button>'
    '<select id="sf-jump" aria-label="Jump to slide"></select>'
    '<button type="button" id="sf-next" title="Next slide (\u2192)">\u203a</button>'
    '<span class="sf-sep"></span>'
    '<button type="button" id="sf-grid-btn" aria-pressed="false" title="Slide overview (G)">\u229e Slides</button>'
    '<button type="button" id="sf-zoom-btn" title="Expand & pan/zoom (Z or double-click plot)">\u2922 Zoom</button>'
    '<span class="sf-sep"></span>'
    '<button type="button" id="sf-cppng-btn" title="Copy current slide as high-DPI PNG">\u29c9 PNG</button>'
    '<button type="button" id="sf-dlpng-btn" title="Download current slide as PNG">\u2913 PNG</button>'
    '<button type="button" id="sf-dl-btn" title="Download current slide as SVG">\u2913 SVG</button>'
    '<button type="button" id="sf-fs-btn" title="Toggle fullscreen (F)">\u26f6</button>'
    "</nav>\n"
    '<div class="sf-progress" id="sf-progress"></div>'
)


def _split_toc_columns(entries: list[SectionRecord], ncols: int) -> list[list[SectionRecord]]:
    """Partition TOC entries into ``ncols`` columns, keeping subsections with their section when practical."""
    if ncols <= 1 or len(entries) <= 1:
        return [entries]
    if ncols == 2:
        half = len(entries) / 2.0
        sec_starts = [i for i in range(1, len(entries)) if entries[i].level == 1]
        if sec_starts:
            split_idx = min(sec_starts, key=lambda idx: abs(idx - half))
            if 0 < split_idx < len(entries):
                return [entries[:split_idx], entries[split_idx:]]
    chunk = max(1, (len(entries) + ncols - 1) // ncols)
    return [entries[i:i + chunk] for i in range(0, len(entries), chunk)]


class _TocSlideSpec:
    """Deferred configuration for a :meth:`Presentation.addTocSlide` slide."""

    def __init__(
        self,
        slide: Slide,
        base_contents_len: int,
        base_defs_len: int,
        columns: int | None,
        show_subsections: bool,
        show_slide_numbers: bool,
        highlight_section: int | None,
        card: bool,
    ) -> None:
        """Record the target slide and layout options for deferred TOC population."""
        self.slide = slide
        self.base_contents_len = base_contents_len
        self.base_defs_len = base_defs_len
        self.columns = columns
        self.show_subsections = show_subsections
        self.show_slide_numbers = show_slide_numbers
        self.highlight_section = highlight_section
        self.card = card


class _BibSlideSpec:
    """Deferred configuration for an explicit :meth:`Presentation.addReferencesSlide` slide."""

    def __init__(
        self,
        slide: Slide,
        base_contents_len: int,
        base_defs_len: int,
        title: str,
        subtitle: str | None,
        card: bool,
        footer: str | None,
        notes: str | Sequence[str] | None,
        style: SlideStyle,
    ) -> None:
        """Record the first bibliography slide and options for deferred population and pagination."""
        self.slide = slide
        self.base_contents_len = base_contents_len
        self.base_defs_len = base_defs_len
        self.title = title
        self.subtitle = subtitle
        self.card = card
        self.footer = footer
        self.notes = notes
        self.style = style


def _collect_canvas_texts(canvas: Canvas) -> list[str]:
    """Recursively collect raw SVG/text fragments from ``canvas`` and any child panel slots."""
    chunks: list[str] = []
    for item in canvas.contents:
        if isinstance(item, str):
            chunks.append(item)
        elif hasattr(item, "plot"):
            chunks.extend(_collect_canvas_texts(item.plot))
    return chunks


class Presentation:
    """A self-contained HTML slide deck of SVG :class:`Slide` figures.

    Build slides with :meth:`addTitleSlide`, :meth:`addTocSlide`,
    :meth:`addSection` and :meth:`addSlide` (or attach any existing
    :class:`~svgflow.Canvas`, :class:`~svgflow.Plot`, :class:`~svgflow.Figure`
    or :class:`~svgflow.Flow` via ``canvas=...``), then call :meth:`save` to
    write one standalone ``.html`` file with no external dependencies.
    """

    def __init__(
        self,
        title: str = "Presentation",
        *,
        subtitle: str | None = None,
        aspect: SlideAspect = "16:9",
        height: Number | None = None,
        width: Number | None = None,
        theme: SlideThemeName | None = None,
        style: SlideStyle | SlideThemeName | None = None,
        font: FontInput | None = None,
        footer: str | None = None,
        slide_numbers: bool = True,
        tooltips: bool = True,
        numbering: NumberingMode = "flat",
        references: Mapping[str, Any] | Iterable[Any] | None = None,
        auto_references: bool = True,
        references_title: str = "References",
        math: bool = True,
        executables: ExecutablePaths | None = None,
    ) -> None:
        """Create an empty deck with shared slide dimensions, theme, numbering mode, references and math."""
        if height is None or width is None:
            if aspect not in ASPECT_SIZES:
                raise ValueError(f"unknown aspect {aspect!r}; choose one of {tuple(ASPECT_SIZES)} or pass height and width")
            default_h, default_w = ASPECT_SIZES[aspect]
            height = default_h if height is None else height
            width = default_w if width is None else width
        if height <= 0 or width <= 0:
            raise ValueError("slide height and width must be positive")
        self.title = title
        self.subtitle = subtitle
        self.height = height
        self.width = width
        self._custom_style_padding: bool = isinstance(style, SlideStyle)
        self.style = _resolve_style(style, theme, font=font)
        self.footer = footer
        self.slide_numbers = bool(slide_numbers)
        self.tooltips = bool(tooltips)
        self.numbering = normalize_numbering_mode(numbering)
        self.auto_references = bool(auto_references)
        self.references_title = str(references_title)
        self.math = bool(math)
        self._refs = RefBook(self.numbering)
        self.executables = executables
        self._slides: list[tuple[str | None, Canvas]] = []
        self._toc_specs: list[_TocSlideSpec] = []
        self._bib_spec: _BibSlideSpec | None = None
        self._active_slides: list[tuple[str | None, Canvas]] | None = None
        self._in_render_session: bool = False
        if references is not None:
            self.addReferences(references)

    @classmethod
    def themes(cls) -> list[str]:
        """Return all built-in slide theme preset names."""
        return SlideStyle.themes()

    @property
    def font(self) -> str | None:
        """Default registered font name applied across slides and presentation UI (or ``None``)."""
        return self.style.font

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
        """Register a TTF/OTF/WOFF font and optionally set it as this presentation's default font."""
        spec = register_font(name, regular, bold, italic, bold_italic, family=family, embed=embed)
        if make_default:
            self.style = self.style.copy(font=spec.name)
        return spec

    def _slideStyle(
        self,
        style: SlideStyle | SlideThemeName | None,
        theme: SlideThemeName | None,
        font: FontInput | None,
    ) -> SlideStyle:
        """Resolve per-slide ``style``/``theme``/``font`` inheriting from ``self.style``."""
        if style is not None or theme is not None:
            return _resolve_style(style, theme, font=font, fallback_font=self.style.font)
        if font is not None:
            return self.style.copy(font=resolve_font(font))
        return self.style

    @property
    def slides(self) -> list[Canvas]:
        """All slide canvases in presentation order."""
        return [canvas for _, canvas in self._slides]

    def __len__(self) -> int:
        """Number of slides in the deck."""
        return len(self._slides)

    def _indexOfSlide(self, target: Canvas) -> int | None:
        """Return the 0-based slide index of ``target`` in the active or stored deck, or ``None``."""
        pool = self._active_slides if self._active_slides is not None else self._slides
        for idx, (_, canvas) in enumerate(pool):
            if canvas is target:
                return idx
        return None

    def _activeSlideCount(self) -> int:
        """Return the total slide count in the active render session (or ``len(self._slides)``)."""
        pool = self._active_slides if self._active_slides is not None else self._slides
        return len(pool)

    def ref(self, label: str) -> str:
        """Return resolved reference text (e.g. ``'Figure 1'``) or a forward ``'{ref:label}'`` token.

        Both backward and forward references work inside slide titles, bullets,
        text boxes and captions; in the HTML viewer, references pointing to
        another slide become clickable links that jump to that slide.
        """
        return self._refs.ref_token_or_text(label)

    def cite(self, keys: str | Sequence[str]) -> str:
        """Return a ``'{cite:...}'`` inline IEEE citation token for one or more reference keys."""
        return self._refs.cite_token(keys)

    def addReference(self, key: str, text: str, *, url: str | None = None) -> "Presentation":
        """Register one reference entry under ``key`` with display ``text`` and an optional ``url``."""
        self._refs.add_reference(key, text, url=url)
        return self

    def addReferences(self, entries: Mapping[str, Any] | Iterable[Any]) -> "Presentation":
        """Register multiple references from a mapping (``{key: text}`` or ``{key: (text, url)}``) or sequence."""
        self._refs.add_references(entries)
        return self

    def addReferencesSlide(
        self,
        title: str | None = None,
        *,
        subtitle: str | None = None,
        card: bool = False,
        footer: str | None = None,
        notes: str | Sequence[str] | None = None,
        theme: SlideThemeName | None = None,
        style: SlideStyle | SlideThemeName | None = None,
        font: FontInput | None = None,
    ) -> Slide:
        """Append an IEEE-numbered References slide populated automatically from registered references.

        When omitted and ``auto_references=True`` (default), one or more
        References slides are appended automatically at the end of the deck
        whenever any references have been registered. Long reference lists
        paginate across continuation slides automatically at render time.
        """
        s = self._slideStyle(style, theme, font)
        foot = self.footer if footer is None else (footer or None)
        resolved_title = self.references_title if title is None else str(title)
        self._refs.bind_pending_sections(len(self._slides))
        slide = Slide(
            self.height,
            self.width,
            rows=1,
            cols=1,
            title=resolved_title,
            subtitle=subtitle,
            style=s,
            footer=foot,
            notes=notes,
            tooltips=self.tooltips,
            numbering=self.numbering,
            math=self.math,
            executables=self.executables,
            _reserve_footer=bool(foot or self.slide_numbers),
            _custom_style_padding=isinstance(style, SlideStyle) or self._custom_style_padding,
        )
        slide._deck = self
        self._slides.append((resolved_title, slide))
        self._bib_spec = _BibSlideSpec(
            slide=slide,
            base_contents_len=len(slide.contents),
            base_defs_len=len(slide.defs),
            title=resolved_title,
            subtitle=subtitle,
            card=card,
            footer=foot,
            notes=notes,
            style=s,
        )
        return slide

    def addSection(
        self,
        title: str,
        subtitle: str | None = None,
        *,
        divider: bool = False,
        label: str | None = None,
        numbered: bool | None = None,
        notes: str | Sequence[str] | None = None,
        theme: SlideThemeName | None = None,
        style: SlideStyle | SlideThemeName | None = None,
        font: FontInput | None = None,
    ) -> Slide | None:
        """Start a new numbered section for TOC slides, cross-references and section-scoped numbering.

        When ``divider=False`` (default), no extra slide is added and the TOC
        entry points to the next slide created after this call. When
        ``divider=True``, a centered section-divider :class:`Slide` is appended
        and returned. ``label`` registers the section for ``{ref:label}``.
        """
        div_idx = len(self._slides) if divider else None
        rec = self._refs.add_section(
            title,
            level=1,
            subtitle=subtitle,
            label=label,
            numbered=numbered,
            slide_index=div_idx,
        )
        if not divider:
            return None
        s = self._slideStyle(style, theme, font)
        slide = Slide(
            self.height,
            self.width,
            rows=1,
            cols=1,
            style=s,
            show_rule=False,
            notes=notes,
            tooltips=self.tooltips,
            numbering=self.numbering,
            math=self.math,
            executables=self.executables,
        )
        slide._deck = self
        heading = f"{rec.number}. {title}" if rec.number is not None else title
        slide.title = heading
        slide.subtitle = subtitle

        pad = float(s.padding)
        max_w = float(max(self.width - 2.4 * pad, 80))
        hx = (float(self.width) - max_w) / 2.0
        cx = float(self.width) / 2.0
        ksize = round(0.85 * float(s.body_size), 1)
        tsize = round(1.32 * float(s.title_size), 1)
        ssize = round(1.15 * float(s.subtitle_size), 1)
        kicker = f"SECTION {rec.number}" if rec.number is not None else None
        kh = (1.3 * ksize + 14) if kicker else 0.0
        th = slide._measureHeadingHeight(title, max_w, size=tsize, bold=True, line_height=1.18) if title else 0.0
        sh = slide._measureHeadingHeight(subtitle, max_w, size=ssize, bold=False, line_height=1.3) if subtitle else 0.0
        total = kh + th + (22 + sh if subtitle else 0) + 22
        y = max(pad, (float(self.height) - total) / 2.0)
        if kicker:
            slide.addText(
                kicker,
                cx,
                y,
                color=s.accent_color,
                size=ksize,
                weight="bold",
                anchor="middle",
                baseline="hanging",
            )
            y += kh
        else:
            slide.addLine(cx - 36, y, cx + 36, y, color=s.accent_color, thickness=4.5)
            y += 22
        if title:
            _, th_drawn = slide._addTextOrMathHeading(
                title,
                hx,
                y,
                max_w,
                color=s.title_color,
                size=tsize,
                bold=True,
                line_height=1.18,
                align="center",
            )
            y += th_drawn
        if subtitle:
            y += 20
            slide._addTextOrMathHeading(
                subtitle,
                hx,
                y,
                max_w,
                color=s.subtitle_color,
                size=ssize,
                bold=False,
                line_height=1.3,
                align="center",
            )
        self._slides.append((heading, slide))
        return slide

    def addSubsection(
        self,
        title: str,
        *,
        label: str | None = None,
        numbered: bool | None = None,
    ) -> None:
        """Register a numbered subsection (e.g. ``1.1``) pointing to the next slide."""
        self._refs.add_section(title, level=2, label=label, numbered=numbered, slide_index=None)

    def addTocSlide(
        self,
        title: str = "Outline",
        *,
        subtitle: str | None = None,
        columns: int | None = None,
        show_subsections: bool = True,
        show_slide_numbers: bool = True,
        current_section: bool | int = False,
        card: bool = False,
        footer: str | None = None,
        notes: str | Sequence[str] | None = None,
        theme: SlideThemeName | None = None,
        style: SlideStyle | SlideThemeName | None = None,
        font: FontInput | None = None,
    ) -> Slide:
        """Append a LaTeX Beamer-style Table of Contents slide populated from all sections.

        May be called at the beginning of the deck *before* :meth:`addSection`
        calls; entries and target slide numbers are filled in automatically
        when the presentation is rendered. Pass ``current_section=True`` after
        :meth:`addSection` to highlight the active section and dim the others.
        In the HTML viewer, clicking any TOC row jumps directly to that slide.
        """
        s = self._slideStyle(style, theme, font)
        foot = self.footer if footer is None else (footer or None)
        slide = Slide(
            self.height,
            self.width,
            rows=1,
            cols=1,
            title=title,
            subtitle=subtitle,
            style=s,
            footer=foot,
            notes=notes,
            tooltips=self.tooltips,
            numbering=self.numbering,
            math=self.math,
            executables=self.executables,
            _reserve_footer=bool(foot or self.slide_numbers),
            _custom_style_padding=isinstance(style, SlideStyle) or self._custom_style_padding,
        )
        slide._deck = self
        if current_section is True:
            hi: int | None = self._refs.current_section_number or 1
        elif current_section is False:
            hi = None
        else:
            hi = int(current_section)
        self._slides.append((title, slide))
        self._toc_specs.append(
            _TocSlideSpec(
                slide=slide,
                base_contents_len=len(slide.contents),
                base_defs_len=len(slide.defs),
                columns=columns,
                show_subsections=show_subsections,
                show_slide_numbers=show_slide_numbers,
                highlight_section=hi,
                card=card,
            )
        )
        return slide

    def _prepareTocSlides(self) -> None:
        """Populate or refresh every registered TOC slide from collected section records."""
        if not self._toc_specs:
            return
        total_slides = max(1, self._activeSlideCount())
        for spec in self._toc_specs:
            slide = spec.slide
            del slide.contents[spec.base_contents_len:]
            del slide.defs[spec.base_defs_len:]
            slide._occupied.clear()
            slide._slots.clear()
            s = slide.slide_style
            ix, iy, iw, ih = slide._prepareTextCell(0, 0, 1, 1, None, spec.card, None, None, 22 if spec.card else 8)
            entries = [
                rec
                for rec in self._refs.sections
                if rec.level == 1 or (spec.show_subsections and rec.level == 2)
            ]
            if not entries:
                slide.addText("No sections defined.", ix, iy + 12, color=s.muted_color, size=s.body_size, anchor="start", baseline="hanging")
                continue

            sec_size = min(float(s.heading_size), 22.0)
            sub_size = round(0.84 * sec_size, 1)
            sec_h = 2.15 * sec_size
            sub_h = 1.62 * sub_size
            if spec.columns is not None:
                ncols = int(spec.columns)
            else:
                one_col_h = sum(sec_h if e.level == 1 else sub_h for e in entries)
                ncols = 2 if (len(entries) >= 4 and one_col_h > ih) else 1
            ncols = max(1, min(ncols, len(entries)))
            cols_entries = _split_toc_columns(entries, ncols)
            col_gap = 38.0 if ncols > 1 else 0.0
            col_w = (iw - col_gap * (ncols - 1)) / ncols
            max_col_h = max(
                sum(sec_h if e.level == 1 else sub_h for e in col_list) for col_list in cols_entries
            )
            if max_col_h > ih and max_col_h > 0:
                shrink = max(0.55, ih / max_col_h)
                sec_size = round(sec_size * shrink, 1)
                sub_size = round(sub_size * shrink, 1)
                sec_h *= shrink
                sub_h *= shrink

            font = slide.default_font or DEFAULT_FONT
            slide.used_fonts.add(font)
            font_esc = xml_escape(get_font(font).css_family(), {'"': "&quot;"})
            badge_bg = _blend_hex(s.card_color, s.accent_color, 0.22)

            for c_idx, col_list in enumerate(cols_entries):
                cx = ix + c_idx * (col_w + col_gap)
                col_total_h = sum(sec_h if e.level == 1 else sub_h for e in col_list)
                cur_y = iy + max(0.0, (ih - col_total_h) * 0.22)
                for entry in col_list:
                    rh = sec_h if entry.level == 1 else sub_h
                    target = entry.slide_index if entry.slide_index is not None else (total_slides - 1)
                    target = max(0, min(total_slides - 1, target))
                    dim = spec.highlight_section is not None and entry.section_num != spec.highlight_section
                    op_attr = ' opacity="0.38"' if dim else ""
                    page_txt = str(target + 1) if spec.show_slide_numbers else ""
                    page_w = (text_width(page_txt, sub_size, font=font) + 14.0) if page_txt else 0.0

                    row_parts = [
                        f'<g class="sf-toc-item" data-sf-goto="{target}"{op_attr}>',
                        f'<rect class="sf-toc-hit" x="{cx:.2f}" y="{cur_y:.2f}" width="{col_w:.2f}" height="{rh:.2f}" rx="8" fill="#000000" fill-opacity="0" stroke="none"/>',
                    ]
                    if entry.level == 1:
                        mid_y = cur_y + rh / 2.0
                        if entry.number is not None:
                            bw = max(34.0, text_width(entry.number, sec_size * 0.88, font=font, bold=True) + 18.0)
                            bh = 1.46 * sec_size
                            by = mid_y - bh / 2.0
                            row_parts.append(
                                f'<rect x="{cx + 6:.2f}" y="{by:.2f}" width="{bw:.2f}" height="{bh:.2f}" rx="7" fill="{badge_bg}" stroke="none"/>'
                            )
                            row_parts.append(
                                f'<text x="{cx + 6 + bw / 2:.2f}" y="{mid_y + 0.32 * sec_size:.2f}" fill="{s.accent_color}" '
                                f'font-family="{font_esc}" font-size="{round(sec_size * 0.88, 1)}" font-weight="bold" text-anchor="middle">{xml_escape(entry.number)}</text>'
                            )
                            tx = cx + 6 + bw + 14.0
                        else:
                            row_parts.append(
                                f'<circle cx="{cx + 14:.2f}" cy="{mid_y:.2f}" r="{max(3.0, 0.2 * sec_size):.2f}" fill="{s.accent_color}" stroke="none"/>'
                            )
                            tx = cx + 28.0
                        avail = max(40.0, col_w - (tx - cx) - page_w - 10.0)
                        lbl = _ellipsize_line(entry.title, sec_size, avail, font, True, enable_math=slide.math)
                        row_parts.append(
                            f'<text x="{tx:.2f}" y="{mid_y + 0.34 * sec_size:.2f}" fill="{s.title_color}" '
                            f'font-family="{font_esc}" font-size="{sec_size}" font-weight="bold" text-anchor="start">{xml_escape(lbl)}</text>'
                        )
                        if page_txt:
                            lx1 = tx + _toc_line_width(lbl, sec_size, font, True, slide.math) + 10.0
                            lx2 = cx + col_w - page_w - 4.0
                            if lx2 - lx1 > 18.0:
                                row_parts.append(
                                    f'<line x1="{lx1:.2f}" y1="{mid_y + 0.12 * sec_size:.2f}" x2="{lx2:.2f}" y2="{mid_y + 0.12 * sec_size:.2f}" '
                                    f'stroke="{s.rule_color}" stroke-width="1.2" stroke-dasharray="2,5"/>'
                                )
                            row_parts.append(
                                f'<text x="{cx + col_w - 8:.2f}" y="{mid_y + 0.32 * sub_size:.2f}" fill="{s.muted_color}" '
                                f'font-family="{font_esc}" font-size="{sub_size}" font-weight="bold" text-anchor="end">{xml_escape(page_txt)}</text>'
                            )
                    else:
                        mid_y = cur_y + rh / 2.0
                        indent_x = cx + 52.0
                        if entry.number is not None:
                            num_w = text_width(entry.number, sub_size, font=font, bold=True)
                            row_parts.append(
                                f'<text x="{indent_x:.2f}" y="{mid_y + 0.33 * sub_size:.2f}" fill="{s.accent_color}" '
                                f'font-family="{font_esc}" font-size="{sub_size}" font-weight="bold" text-anchor="start">{xml_escape(entry.number)}</text>'
                            )
                            tx = indent_x + num_w + 10.0
                        else:
                            tx = indent_x
                        avail = max(30.0, col_w - (tx - cx) - page_w - 10.0)
                        lbl = _ellipsize_line(entry.title, sub_size, avail, font, False, enable_math=slide.math)
                        row_parts.append(
                            f'<text x="{tx:.2f}" y="{mid_y + 0.33 * sub_size:.2f}" fill="{s.text_color}" '
                            f'font-family="{font_esc}" font-size="{sub_size}" text-anchor="start">{xml_escape(lbl)}</text>'
                        )
                        if page_txt:
                            row_parts.append(
                                f'<text x="{cx + col_w - 8:.2f}" y="{mid_y + 0.32 * sub_size:.2f}" fill="{s.muted_color}" '
                                f'font-family="{font_esc}" font-size="{round(sub_size * 0.94, 1)}" text-anchor="end">{xml_escape(page_txt)}</text>'
                            )
                    row_parts.append("</g>")
                    slide.contents.append("\n".join(row_parts))
                    cur_y += rh

    def addTitleSlide(
        self,
        title: str | None = None,
        subtitle: str | None = None,
        *,
        meta: str | None = None,
        notes: str | Sequence[str] | None = None,
        show_slide_number: bool = False,
        theme: SlideThemeName | None = None,
        style: SlideStyle | SlideThemeName | None = None,
        font: FontInput | None = None,
    ) -> Slide:
        """Append and return a centered title or section-divider slide.

        When ``title`` is omitted, ``self.title`` (and ``self.subtitle``) are
        used. ``meta`` adds an optional author/date line below the subtitle;
        ``notes`` attaches private speaker notes for the Presenter Console (``P``).
        """
        s = self._slideStyle(style, theme, font)
        main_title = self.title if title is None else title
        sub = (self.subtitle if title is None else None) if subtitle is None else subtitle

        slide = Slide(
            self.height,
            self.width,
            rows=1,
            cols=1,
            style=s,
            show_rule=False,
            notes=notes,
            tooltips=self.tooltips,
            numbering=self.numbering,
            math=self.math,
            executables=self.executables,
        )
        slide._deck = self
        slide._show_slide_number = bool(show_slide_number)
        if self._slides:
            self._refs.bind_pending_sections(len(self._slides))
        slide.title = main_title
        slide.subtitle = sub

        pad = float(s.padding)
        max_w = float(max(self.width - 2.4 * pad, 80))
        hx = (float(self.width) - max_w) / 2.0
        cx = float(self.width) / 2.0
        tsize = round(1.42 * float(s.title_size), 1)
        ssize = round(1.22 * float(s.subtitle_size), 1)
        msize = round(0.85 * float(s.body_size), 1)

        th = slide._measureHeadingHeight(main_title, max_w, size=tsize, bold=True, line_height=1.18) if main_title else 0.0
        sh = slide._measureHeadingHeight(sub, max_w, size=ssize, bold=False, line_height=1.3) if sub else 0.0
        mh = slide._measureHeadingHeight(meta, max_w, size=msize, bold=False, line_height=1.3) if meta else 0.0
        total = th + (26 + sh if sub else 0) + (28 + mh if meta else 0) + 22
        y = max(pad, (float(self.height) - total) / 2.0)

        # Short centered accent bar above the main title.
        slide.addLine(cx - 36, y, cx + 36, y, color=s.accent_color, thickness=4.5)
        y += 24
        if main_title:
            _, th_drawn = slide._addTextOrMathHeading(
                main_title,
                hx,
                y,
                max_w,
                color=s.title_color,
                size=tsize,
                bold=True,
                line_height=1.18,
                align="center",
            )
            y += th_drawn
        if sub:
            y += 20
            _, sh_drawn = slide._addTextOrMathHeading(
                sub,
                hx,
                y,
                max_w,
                color=s.subtitle_color,
                size=ssize,
                bold=False,
                line_height=1.3,
                align="center",
            )
            y += sh_drawn
        if meta:
            y += 28
            slide._addTextOrMathHeading(
                meta,
                hx,
                y,
                max_w,
                color=s.muted_color,
                size=msize,
                bold=False,
                line_height=1.3,
                align="center",
            )

        self._slides.append((main_title, slide))
        return slide

    def addSlide(
        self,
        title: str | None = None,
        *,
        subtitle: str | None = None,
        rows: int = 1,
        cols: int = 1,
        canvas: Canvas | None = None,
        width_ratios: Sequence[Number] | None = None,
        height_ratios: Sequence[Number] | None = None,
        wspace: Number | None = None,
        hspace: Number | None = None,
        padding: Number | None = None,
        show_rule: bool = True,
        footer: str | None = None,
        show_slide_number: bool | None = None,
        notes: str | Sequence[str] | None = None,
        caption: str | None = None,
        label: str | None = None,
        numbered: bool | None = None,
        theme: SlideThemeName | None = None,
        style: SlideStyle | SlideThemeName | None = None,
        font: FontInput | None = None,
        tooltips: bool | None = None,
    ) -> Slide:
        """Create, append and return a :class:`Slide` (or wrap an existing ``canvas``).

        Pass ``canvas`` (any :class:`~svgflow.Canvas`, :class:`~svgflow.Plot`,
        :class:`~svgflow.Figure` or :class:`~svgflow.Flow`) to embed an already
        drawn figure as a slide (with optional ``caption``, ``label`` and
        ``numbered``). If ``canvas`` is already a :class:`Slide` and no new
        ``title``/``subtitle``/``caption`` is requested, it is appended directly.
        ``notes`` attaches private speaker notes for the Presenter Console (``P``).
        """
        if canvas is not None and not isinstance(canvas, Canvas):
            raise TypeError("canvas must be an svgflow Canvas (Canvas, Plot, Figure, Flow, Slide)")
        self._refs.bind_pending_sections(len(self._slides))
        if isinstance(canvas, Slide) and title is None and subtitle is None and caption is None and label is None:
            if notes is not None:
                canvas.addNotes(notes)
            canvas._deck = self
            eff_num = self.slide_numbers if show_slide_number is None else bool(show_slide_number)
            if show_slide_number is not None:
                canvas._show_slide_number = bool(show_slide_number)
            if eff_num and canvas._show_slide_number is not False and canvas._slots and canvas._col_x and canvas._row_y:
                short_d = float(min(canvas.height, canvas.width))
                d_sc = (short_d / 720.0) if (short_d < 680.0 or short_d > 820.0) else 1.0
                f_sz = max(12.0, round(0.65 * float(canvas.slide_style.body_size) * d_sc, 1))
                max_gy1 = float(canvas.height) - round(0.9 * float(canvas._effective_pad) + f_sz, 2)
                gx0 = float(canvas._col_x[0])
                gx1 = float(canvas._col_x[-1] + canvas._col_w[-1])
                gy0 = float(canvas._row_y[0])
                gy1 = float(canvas._row_y[-1] + canvas._row_h[-1])
                if gy1 > max_gy1 + 0.5:
                    canvas._reflowSlideGrid(gx0, gy0, max(60.0, gx1 - gx0), max(40.0, max_gy1 - gy0))
            self._slides.append((canvas.title, canvas))
            return canvas

        s = self._slideStyle(style, theme, font)
        foot = self.footer if footer is None else (footer or None)
        eff_show_num = self.slide_numbers if show_slide_number is None else bool(show_slide_number)
        slide = Slide(
            self.height,
            self.width,
            rows=1 if canvas is not None else rows,
            cols=1 if canvas is not None else cols,
            title=title,
            subtitle=subtitle,
            style=s,
            wspace=wspace,
            hspace=hspace,
            padding=padding,
            width_ratios=None if canvas is not None else width_ratios,
            height_ratios=None if canvas is not None else height_ratios,
            show_rule=show_rule,
            footer=foot,
            notes=notes,
            tooltips=self.tooltips if tooltips is None else tooltips,
            numbering=self.numbering,
            math=self.math,
            executables=self.executables,
            _reserve_footer=bool(foot or eff_show_num),
            _custom_style_padding=isinstance(style, SlideStyle) or self._custom_style_padding,
        )
        slide._deck = self
        slide._show_slide_number = show_slide_number
        self._slides.append((title, slide))
        if canvas is not None:
            slide.placeCanvas(canvas, 0, 0, fit=True, caption=caption, label=label, numbered=numbered)
        return slide

    def _layoutBibEntries(
        self,
        ordered: list[BibEntry],
        iw: float,
        ih: float,
        sz: float,
        font: str,
    ) -> tuple[float, list[tuple[BibEntry, list[str], str | None, bool, float]]]:
        """Measure ``ordered`` bibliography entries at ``sz`` across width ``iw``."""
        lh = 1.32
        url_sz = round(0.88 * sz, 2)
        num_col_w = max(text_width(f"[{max(len(ordered), 1)}]", sz, font=font, bold=True) + 12.0, 2.2 * sz)
        avail_w = max(iw - num_col_w - 4.0, 60.0)
        measured: list[tuple[BibEntry, list[str], str | None, bool, float]] = []
        for entry in ordered:
            lines = wrap_text(entry.text, sz, avail_w, font=font) or [entry.text]
            url_lbl: str | None = None
            url_newline = False
            h = len(lines) * lh * sz
            if entry.url:
                url_lbl = "\u2197 " + format_url_label(entry.url, max_len=60)
                inline_w = text_width(lines[-1], sz, font=font) + 10.0 + text_width(url_lbl, url_sz, font=font)
                if inline_w <= avail_w:
                    url_newline = False
                else:
                    url_newline = True
                    h += 1.24 * url_sz
            measured.append((entry, lines, url_lbl, url_newline, h))
        return num_col_w, measured

    def _drawBibPage(
        self,
        slide: Slide,
        card: bool,
        num_col_w: float,
        sz: float,
        page_items: list[tuple[BibEntry, list[str], str | None, bool, float]],
    ) -> None:
        """Draw one page of measured IEEE bibliography entries onto ``slide``."""
        s = slide.slide_style
        ix, iy, _iw, _ih = slide._prepareTextCell(0, 0, 1, 1, None, card, None, None, 22 if card else 6)
        font = slide.default_font or DEFAULT_FONT
        slide.used_fonts.add(font)
        font_esc = xml_escape(get_font(font).css_family(), {'"': "&quot;"})
        lh = 1.32
        step = lh * sz
        url_sz = round(0.88 * sz, 2)
        item_gap = 0.52 * sz
        tx = ix + num_col_w
        badge_x = ix + num_col_w - 10.0
        cur_y = iy + 4.0

        for entry, lines, url_lbl, url_newline, item_h in page_items:
            base_y = cur_y + 0.82 * sz
            parts: list[str] = [
                f'<g class="sf-bib-entry">',
                f'<text x="{badge_x:.2f}" y="{base_y:.2f}" fill="{s.accent_color}" '
                f'font-family="{font_esc}" font-size="{sz}" font-weight="bold" '
                f'text-anchor="end">[{entry.number}]</text>',
            ]
            for line_i, line in enumerate(lines):
                ly = base_y + line_i * step
                parts.append(
                    f'<text x="{tx:.2f}" y="{ly:.2f}" fill="{s.text_color}" '
                    f'font-family="{font_esc}" font-size="{sz}" text-anchor="start">{xml_escape(line)}</text>'
                )
            if entry.url and url_lbl:
                safe_url = xml_escape(entry.url, {'"': "&quot;"})
                if url_newline:
                    ux = tx
                    uy = base_y + (len(lines) - 1) * step + 1.24 * url_sz
                else:
                    ux = tx + text_width(lines[-1], sz, font=font) + 10.0
                    uy = base_y + (len(lines) - 1) * step
                parts.append(
                    f'<a href="{safe_url}" xlink:href="{safe_url}" target="_blank" rel="noopener noreferrer">'
                    f'<text class="sf-bib-link" x="{ux:.2f}" y="{uy:.2f}" fill="{s.accent_color}" '
                    f'font-family="{font_esc}" font-size="{url_sz}" text-anchor="start">{xml_escape(url_lbl)}</text>'
                    "</a>"
                )
            parts.append("</g>")
            slide.contents.append("\n".join(parts))
            cur_y += item_h + item_gap

    def _buildBibliographySlides(
        self,
        ordered: list[BibEntry],
        first_slide: Slide,
        base_contents_len: int,
        base_defs_len: int,
        base_title: str,
        subtitle: str | None,
        card: bool,
        footer: str | None,
        style: SlideStyle,
    ) -> list[tuple[str, Slide]]:
        """Populate ``first_slide`` and return ``[(title, slide), ...]`` (paginating when needed)."""
        del first_slide.contents[base_contents_len:]
        del first_slide.defs[base_defs_len:]
        first_slide._occupied.clear()
        first_slide._slots.clear()

        if not ordered:
            ix, iy, _iw, _ih = first_slide._prepareTextCell(0, 0, 1, 1, None, card, None, None, 22 if card else 6)
            first_slide.addText(
                "No references defined.",
                ix,
                iy + 12,
                color=style.muted_color,
                size=style.body_size,
                anchor="start",
                baseline="hanging",
            )
            return [(base_title, first_slide)]

        # Probe available cell geometry without permanently claiming the cell:
        _cx, _cy, cell_w, cell_h = first_slide.cellBox(0, 0, 1, 1)
        inner_pad = 22.0 if card else 6.0
        iw = max(cell_w - 2 * inner_pad, 40.0)
        ih = max(cell_h - 2 * inner_pad - 4.0, 40.0)
        font = first_slide.default_font or DEFAULT_FONT

        max_sz = min(round(0.86 * float(style.body_size), 2), 17.5)
        floor_single_sz = 13.0

        def total_height(items: list[tuple[BibEntry, list[str], str | None, bool, float]], sz: float) -> float:
            """Return total vertical height for ``items`` with ``0.52 * sz`` inter-item spacing."""
            if not items:
                return 0.0
            return sum(it[4] for it in items) + 0.52 * sz * (len(items) - 1)

        num_w_max, items_max = self._layoutBibEntries(ordered, iw, ih, max_sz, font)
        if total_height(items_max, max_sz) <= ih:
            self._drawBibPage(first_slide, card, num_w_max, max_sz, items_max)
            return [(base_title, first_slide)]

        num_w_min, items_min = self._layoutBibEntries(ordered, iw, ih, floor_single_sz, font)
        if total_height(items_min, floor_single_sz) <= ih:
            lo, hi = floor_single_sz, max_sz
            best_sz, best_nw, best_items = floor_single_sz, num_w_min, items_min
            for _ in range(12):
                mid = (lo + hi) / 2.0
                nw_m, it_m = self._layoutBibEntries(ordered, iw, ih, mid, font)
                if total_height(it_m, mid) <= ih:
                    lo = mid
                    best_sz, best_nw, best_items = round(mid, 2), nw_m, it_m
                else:
                    hi = mid
            self._drawBibPage(first_slide, card, best_nw, best_sz, best_items)
            return [(base_title, first_slide)]

        # Paginate across multiple slides at a comfortable reading size:
        page_sz = max(14.0, min(max_sz, round(0.76 * float(style.body_size), 2)))
        page_nw, all_items = self._layoutBibEntries(ordered, iw, ih, page_sz, font)
        gap = 0.52 * page_sz
        pages: list[list[tuple[BibEntry, list[str], str | None, bool, float]]] = []
        cur_page: list[tuple[BibEntry, list[str], str | None, bool, float]] = []
        cur_h = 0.0
        for item in all_items:
            add_h = item[4] if not cur_page else (gap + item[4])
            if cur_page and cur_h + add_h > ih:
                pages.append(cur_page)
                cur_page = [item]
                cur_h = item[4]
            else:
                cur_page.append(item)
                cur_h += add_h
        if cur_page:
            pages.append(cur_page)

        n_pages = len(pages)
        out_slides: list[tuple[str, Slide]] = []
        for p_idx, page_entries in enumerate(pages):
            page_title = f"{base_title} ({p_idx + 1}/{n_pages})" if n_pages > 1 else base_title
            if p_idx == 0:
                sl = first_slide
                if n_pages > 1:
                    # Rebuild first_slide header only if paginated, keeping user's slide object for page 1:
                    sl.title = page_title
            else:
                sl = Slide(
                    self.height,
                    self.width,
                    rows=1,
                    cols=1,
                    title=page_title,
                    subtitle=subtitle,
                    style=style,
                    footer=footer,
                    tooltips=self.tooltips,
                    numbering=self.numbering,
                    math=self.math,
                    executables=self.executables,
                    _reserve_footer=bool(footer or self.slide_numbers),
                    _custom_style_padding=self._custom_style_padding,
                )
                sl._deck = self
            self._drawBibPage(sl, card, page_nw, page_sz, page_entries)
            out_slides.append((page_title, sl))
        return out_slides

    def _prepareDeferredSlides(self) -> list[tuple[str | None, Canvas]]:
        """Assign IEEE citation numbers and populate deferred TOC and References slides."""
        raw_chunks: list[str] = []
        for idx, (lbl, canvas) in enumerate(self._slides):
            if self._bib_spec is not None and canvas is self._bib_spec.slide:
                continue
            if lbl:
                raw_chunks.append(str(lbl))
            raw_chunks.extend(_collect_canvas_texts(canvas))

        ordered_bib = self._refs.assign_citation_numbers(raw_chunks, strict=True)
        for e in ordered_bib:
            e.slide_index = None

        render_slides: list[tuple[str | None, Canvas]] = list(self._slides)

        if self._bib_spec is not None:
            spec = self._bib_spec
            pos = next((i for i, (_, c) in enumerate(render_slides) if c is spec.slide), len(render_slides) - 1)
            built = self._buildBibliographySlides(
                ordered_bib,
                spec.slide,
                spec.base_contents_len,
                spec.base_defs_len,
                spec.title,
                spec.subtitle,
                spec.card,
                spec.footer,
                spec.style,
            )
            render_slides[pos : pos + 1] = built
            # Assign each BibEntry's target slide_index to the exact page containing it:
            self._bindBibSlideIndices(ordered_bib, built, pos)
        elif ordered_bib and self.auto_references and render_slides:
            foot = self.footer
            first_auto = Slide(
                self.height,
                self.width,
                rows=1,
                cols=1,
                title=self.references_title,
                style=self.style,
                footer=foot,
                tooltips=self.tooltips,
                numbering=self.numbering,
                math=self.math,
                executables=self.executables,
                _reserve_footer=bool(foot or self.slide_numbers),
                _custom_style_padding=self._custom_style_padding,
            )
            first_auto._deck = self
            start_pos = len(render_slides)
            built = self._buildBibliographySlides(
                ordered_bib,
                first_auto,
                len(first_auto.contents),
                len(first_auto.defs),
                self.references_title,
                None,
                False,
                foot,
                self.style,
            )
            if len(built) > 1:
                # Re-create page 1 with "(1/N)" header so multi-page auto-references match page 2..N:
                first_paged = Slide(
                    self.height,
                    self.width,
                    rows=1,
                    cols=1,
                    title=f"{self.references_title} (1/{len(built)})",
                    style=self.style,
                    footer=foot,
                    tooltips=self.tooltips,
                    numbering=self.numbering,
                    math=self.math,
                    executables=self.executables,
                    _reserve_footer=bool(foot or self.slide_numbers),
                    _custom_style_padding=self._custom_style_padding,
                )
                first_paged._deck = self
                built = self._buildBibliographySlides(
                    ordered_bib,
                    first_paged,
                    len(first_paged.contents),
                    len(first_paged.defs),
                    self.references_title,
                    None,
                    False,
                    foot,
                    self.style,
                )
            render_slides.extend(built)
            self._bindBibSlideIndices(ordered_bib, built, start_pos)

        self._active_slides = render_slides
        self._prepareTocSlides()
        return render_slides

    @staticmethod
    def _bindBibSlideIndices(
        ordered: list[BibEntry],
        built_pages: list[tuple[str, Slide]],
        start_pos: int,
    ) -> None:
        """Map each :class:`BibEntry` to the 0-based deck slide index where ``[N]`` was drawn."""
        for offset, (_, sl) in enumerate(built_pages):
            joined = "\n".join(str(c) for c in sl.contents if isinstance(c, str))
            for entry in ordered:
                if entry.slide_index is None and f">[{entry.number}]</text>" in joined:
                    entry.slide_index = start_pos + offset

    @contextmanager
    def _renderSession(self) -> Iterator[list[tuple[str | None, Canvas]]]:
        """Prepare deferred TOC and References slides for one complete deck serialization pass."""
        saved_sec_idx = [rec.slide_index for rec in self._refs.sections]
        saved_lbl_idx = {k: v.slide_index for k, v in self._refs.labels.items()}
        saved_bib_title = self._bib_spec.slide.title if self._bib_spec is not None else None
        try:
            self._in_render_session = True
            # Temporarily shift section/label slide targets after an expanded multi-page explicit bibliography:
            render_slides = self._prepareDeferredSlides()
            if self._bib_spec is not None and len(render_slides) > len(self._slides):
                extra = len(render_slides) - len(self._slides)
                bib_orig_pos = next(
                    (i for i, (_, c) in enumerate(self._slides) if c is self._bib_spec.slide),
                    len(self._slides),
                )
                for rec in self._refs.sections:
                    if rec.slide_index is not None and rec.slide_index > bib_orig_pos:
                        rec.slide_index += extra
                for entry in self._refs.labels.values():
                    if entry.slide_index is not None and entry.slide_index > bib_orig_pos:
                        entry.slide_index += extra
                self._prepareTocSlides()
            yield render_slides
        finally:
            self._in_render_session = False
            self._active_slides = None
            for rec, orig in zip(self._refs.sections, saved_sec_idx):
                rec.slide_index = orig
            for k, orig_idx in saved_lbl_idx.items():
                if k in self._refs.labels:
                    self._refs.labels[k].slide_index = orig_idx
            if self._bib_spec is not None:
                self._bib_spec.slide.title = saved_bib_title

    def _payload(self, compress: bool = False, *, tex_sink: list[str] | None = None) -> tuple[dict[str, Any], set[str]]:
        """Serialize every slide to ID-uniquified inline SVG and collect used fonts."""
        slides, fonts = [], set()
        if self.style.font is not None:
            fonts.add(self.style.font)
        with self._renderSession() as render_slides:
            for i, (label, canvas) in enumerate(render_slides):
                svg, used = canvas._svgDocument(embed_fonts=False)
                if self.math and getattr(canvas, "math", True):
                    svg = upgrade_svg_math_text(svg)
                fonts |= used
                if tex_sink is not None:
                    scan_markup_math_and_tips(
                        svg,
                        tex_sink,
                        include_tips=bool(self.math and self.tooltips and getattr(canvas, "math", True)),
                    )
                slide_ttl = label or getattr(canvas, "title", None) or ""
                if self.math and tex_sink is not None:
                    collect_math_tex(slide_ttl, tex_sink)
                entry: dict[str, Any] = {
                    "t": slide_ttl,
                    "w": canvas.width,
                    "h": canvas.height,
                    **svg_field(uniquify_svg_ids(svg, f"s{i}"), compress),
                }
                if self.math and slide_ttl and has_math_tokens(slide_ttl):
                    plain_ttl = approx_math_plain_text(slide_ttl)
                    if plain_ttl != slide_ttl:
                        entry["pt"] = plain_ttl
                note_txt = getattr(canvas, "notes", "") or ""
                if note_txt:
                    entry["n"] = note_txt
                    if self.math and has_math_tokens(note_txt):
                        entry["nh"] = format_html_segments(
                            note_txt,
                            html.escape,
                            enable_math=True,
                            tex_sink=tex_sink,
                            xhtml=False,
                        )
                slides.append(entry)
        return {"title": self.title, "tooltips": self.tooltips, "slides": slides}, fonts

    @staticmethod
    def _viewerChromeCss(style: SlideStyle) -> str:
        """Build a theme-coordinated ``:root`` CSS override for the presentation stage and HUD bar."""
        acc = str(style.accent_color).strip()
        bg = str(style.background).strip()
        if acc == "#2563eb" and bg == "#ffffff":
            return ""

        def parse_hex(c: str) -> tuple[int, int, int] | None:
            """Parse a ``#rrggbb`` or ``#rgb`` string into an ``(r, g, b)`` tuple."""
            if not c.startswith("#"):
                return None
            h = c[1:]
            if len(h) == 3:
                h = "".join(ch * 2 for ch in h)
            if len(h) != 6:
                return None
            try:
                return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
            except ValueError:
                return None

        acc_rgb = parse_hex(acc)
        if acc_rgb is None:
            return ""
        ar, ag, ab = acc_rgb
        acc_lum = (0.2126 * ar + 0.7152 * ag + 0.0722 * ab) / 255.0
        spread = max(ar, ag, ab) - min(ar, ag, ab)
        if spread < 18 and acc_lum < 0.30:
            hud_acc = "#94a3b8"
        elif acc_lum < 0.38:
            lift = min(0.55, (0.44 - acc_lum) / max(1.0 - acc_lum, 0.2))
            hud_acc = str(_blend_hex(acc, "#ffffff", lift))
        else:
            hud_acc = acc
        hr, hg, hb = parse_hex(hud_acc) or (59, 130, 246)
        acc_fg = str(_blend_hex(hud_acc, "#ffffff", 0.45))

        bg_rgb = parse_hex(bg)
        bg_lum = ((0.2126 * bg_rgb[0] + 0.7152 * bg_rgb[1] + 0.0722 * bg_rgb[2]) / 255.0) if bg_rgb else 1.0
        if bg_lum < 0.25 and bg_rgb is not None:
            # Dark slide theme: frame the slide on a slightly deeper matching stage & bar.
            bar_hex = str(_blend_hex(bg, "#000000", 0.32))
            stage_hex = str(_blend_hex(bg, "#ffffff", 0.055))
            line_hex = str(_blend_hex(stage_hex, hud_acc, 0.24))
        else:
            # Light slide theme: subtly tint the dark theater stage toward the theme's accent hue.
            stage_hex = str(_blend_hex("#1c2029", hud_acc, 0.11))
            bar_hex = str(_blend_hex("#0f1218", hud_acc, 0.08))
            line_hex = str(_blend_hex("#323846", hud_acc, 0.16))
        btn_hex = stage_hex
        btn_hover = str(_blend_hex(stage_hex, "#ffffff", 0.08))
        btn_hover_line = str(_blend_hex(line_hex, "#ffffff", 0.24))
        br, bg_g, bb = parse_hex(bar_hex) or (15, 23, 42)
        return (
            f"\n:root {{ --stage:{stage_hex}; --bar:{bar_hex}; --btn:{btn_hex}; --btn-hover:{btn_hover}; "
            f"--btn-hover-line:{btn_hover_line}; --line:{line_hex}; --accent:{hud_acc}; --accent-fg:{acc_fg}; "
            f"--accent-soft:rgba({hr},{hg},{hb},.20); --accent-grid:rgba({hr},{hg},{hb},.14); "
            f"--bar-fs:rgba({br},{bg_g},{bb},.88); --lb-bg:{bg}; }}\n"
        )

    def toHtml(self, *, compress: bool = True) -> str:
        """Return the complete single-file HTML presentation as a string.

        By default (``compress=True``) every slide's SVG is gzip-compressed and
        base64-encoded; the browser decompresses the slides on load (the
        current slide first). Requires ``DecompressionStream`` support
        (Chrome/Edge 80+, Firefox 113+, Safari 16.4+). Pass
        ``compress=False`` to embed plain, greppable SVG markup instead.
        """
        if not self._slides:
            raise ValueError("the presentation has no slides; call addTitleSlide or addSlide first")
        tex_sink: list[str] = []
        payload, fonts = self._payload(compress, tex_sink=tex_sink)
        chrome_css = self._viewerChromeCss(self.style)
        print_page = f"\n@media print {{ @page {{ size: {self.width}px {self.height}px; margin: 0; }} }}\n"
        page_title = approx_math_plain_text(self.title) if (self.math and has_math_tokens(self.title)) else self.title
        return build_html_page(
            page_title,
            _DECK_CSS + chrome_css + print_page,
            fonts,
            _DECK_BODY,
            payload,
            _DECK_JS,
            page_font=self.style.font,
            katex_tex=tex_sink if tex_sink else None,
        )

    def save(self, filename: str | os.PathLike[str], *, compress: bool = True) -> None:
        """Write :meth:`toHtml` to a UTF-8 ``.html`` file (parent directories must exist).

        Slides are gzip-compressed unless ``compress=False``; see :meth:`toHtml`.
        """
        with open(filename, "w", encoding="utf-8") as f:
            f.write(self.toHtml(compress=compress))

    def _multipageSvgDocument(self, embed_fonts: bool = True) -> tuple[str, set[str]]:
        """Assemble an Inkscape 1.2+ multi-page SVG document containing every slide."""
        if not self._slides:
            raise ValueError("the presentation has no slides; call addTitleSlide or addSlide first")
        w0, h0 = self._slides[0][1].width, self._slides[0][1].height
        pages: list[str] = []
        defs: list[str] = []
        groups: list[str] = []
        fonts: set[str] = set()
        separator = "\n<!--svgflow:defs-end-->\n"
        y_offset = 0.0

        with self._renderSession() as render_slides:
            for i, (label, canvas) in enumerate(render_slides):
                w, h = float(canvas.width), float(canvas.height)
                page_title = label or getattr(canvas, "title", None) or f"Slide {i + 1}"
                safe_label = xml_escape(str(page_title), {'"': "&quot;"})
                pages.append(
                    f'    <inkscape:page x="0" y="{y_offset:.2f}" width="{w}" height="{h}" '
                    f'id="sf_page_{i + 1}" inkscape:label="{safe_label}"/>'
                )
                sub_defs, sub_contents, sub_fonts = canvas._renderParts()
                fonts |= sub_fonts
                block = "\n".join(sub_defs) + separator + "\n".join(sub_contents)
                block = uniquify_svg_ids(block, f"s{i}")
                sub_defs_txt, sub_contents_txt = block.split(separator)
                clip_id = f"sf_page_clip_{i}"
                defs.append(f'<clipPath id="{clip_id}"><rect x="0" y="0" width="{w}" height="{h}"/></clipPath>')
                if sub_defs_txt:
                    defs.append(sub_defs_txt)
                groups.append(
                    f'<g transform="translate(0 {y_offset:.2f})" clip-path="url(#{clip_id})">\n'
                    f"{sub_contents_txt}\n</g>"
                )
                y_offset += h + 100.0

        parts = [
            f'<svg width="{w0}" height="{h0}" viewBox="0 0 {w0} {h0}" '
            'xmlns="http://www.w3.org/2000/svg" '
            'xmlns:xlink="http://www.w3.org/1999/xlink" '
            'xmlns:inkscape="http://www.inkscape.org/namespaces/inkscape" '
            'xmlns:sodipodi="http://sodipodi.sourceforge.net/DTD/sodipodi-0.dtd">',
            "  <sodipodi:namedview>",
            *pages,
            "  </sodipodi:namedview>",
        ]
        font_css = font_face_css(fonts) if embed_fonts else ""
        if defs or font_css:
            parts.append("<defs>")
            if font_css:
                parts.append(f"<style>\n{font_css}\n</style>")
            parts.extend(defs)
            parts.append("</defs>")
        parts.extend(groups)
        parts.append("</svg>")
        return "\n".join(parts), fonts

    def toMultipageSvg(self, *, embed_fonts: bool = True) -> str:
        """Return an Inkscape 1.2+ multi-page SVG containing all slides as pages."""
        return self._multipageSvgDocument(embed_fonts=embed_fonts)[0]

    def export(
        self,
        filename: str | os.PathLike[str],
        export_type: ExportType = "pdf",
        *,
        dpi: int = 192,
        backend: ExportBackend = "inkscape",
    ) -> list[str] | None:
        """Export the presentation to PDF (via Inkscape or Playwright) or per-slide PNG/SVG (via Playwright).

        * ``backend="inkscape"`` (default): exports a multi-page vector ``.pdf``
          via Inkscape (1.2+), exposing registered file-backed fonts via a
          temporary fontconfig setup.
        * ``backend="playwright"`` (requires ``pip install "svgflow[playwright]"``):
          exports a multi-page vector ``.pdf`` (including offline KaTeX math and
          ``@font-face`` fonts without Inkscape or ``pdflatex``), high-DPI
          per-slide ``.png`` images, or standalone KaTeX-hydrated ``.svg`` slides,
          returning the list of written file paths.
        * ``backend="auto"``: selects ``'playwright'`` when installed (or when
          ``export_type`` is ``'svg'``), falling back to ``'inkscape'`` otherwise.
        """
        from .playwright_export import export_presentation_playwright, resolve_export_backend

        eff_backend = resolve_export_backend(backend, export_type=export_type)
        if eff_backend == "playwright":
            return export_presentation_playwright(self, filename, export_type=export_type, dpi=dpi)

        if export_type != "pdf":
            raise ValueError(f"unexpected export type: {export_type!r}; Presentation.export supports 'pdf'")
        svg_markup, fonts = self._multipageSvgDocument(embed_fonts=False)
        executables = self.executables or self._slides[0][1].executables or ExecutablePaths()
        out_path = os.path.abspath(os.fspath(filename))
        with tempfile.TemporaryDirectory() as temp_dir:
            svg_path = os.path.join(temp_dir, "deck.svg")
            with open(svg_path, "w", encoding="utf-8") as f:
                f.write(svg_markup)
            with inkscape_font_env([get_font(name) for name in sorted(fonts)], executables.inkscape) as env:
                try:
                    run(
                        [executables.inkscape, svg_path, "--export-type=pdf", f"--export-filename={out_path}"],
                        check=True,
                        capture_output=True,
                        env=env,
                    )
                except CalledProcessError as e:
                    raise RuntimeError(f"inkscape failed to export the presentation: {e.stderr.decode(errors='ignore')}")
        return None
