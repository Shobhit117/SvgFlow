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
from typing import Any

from .canvas import font_face_css
from .dataframe_plots import DataFramePlots
from .external_figures import uniquify_svg_ids

_CSS = """
:root { --fg:#1f2937; --muted:#6b7280; --line:#e5e7eb; --accent:#2563eb; --bg:#f8fafc; --card:#ffffff; }
* { box-sizing: border-box; }
[hidden] { display: none !important; }
body { margin: 0; font-family: system-ui, -apple-system, "Segoe UI", Roboto, Helvetica, Arial, sans-serif; color: var(--fg); background: var(--bg); }
header { padding: 20px 28px 8px; }
h1 { margin: 0 0 4px; font-size: 1.6rem; font-weight: 650; }
.sf-desc { margin: 4px 0 0; color: var(--muted); white-space: pre-line; }
.sf-view > .sf-desc { margin: 2px 0 18px; }
.sf-tabbar { display: flex; align-items: center; gap: 6px; padding: 8px 28px 0; border-bottom: 1px solid var(--line); }
.sf-tabs { flex: 1; min-width: 0; display: flex; flex-wrap: nowrap; gap: 4px; overflow-x: auto; scrollbar-width: none; margin-bottom: -1px; }
.sf-tabs::-webkit-scrollbar { display: none; }
.sf-tabs button { flex-shrink: 0; white-space: nowrap; font: inherit; padding: 8px 16px; border: 1px solid transparent; border-bottom-color: var(--line); border-radius: 8px 8px 0 0; background: none; color: var(--muted); cursor: pointer; }
.sf-tabs button:hover { color: var(--fg); }
.sf-tabs button[aria-selected="true"] { color: var(--accent); background: var(--bg); border-color: var(--line); border-bottom-color: var(--bg); font-weight: 600; }
.sf-tab-arrow { flex-shrink: 0; font: inherit; width: 28px; height: 30px; margin-bottom: 4px; border: 1px solid #cbd5e1; border-radius: 6px; background: var(--card); color: var(--fg); cursor: pointer; display: inline-flex; align-items: center; justify-content: center; }
.sf-tab-arrow:hover:not(:disabled) { border-color: #94a3b8; }
.sf-tab-arrow:disabled { color: #cbd5e1; cursor: default; }
.sf-tab-jump { flex-shrink: 0; font: inherit; font-size: .86rem; height: 30px; margin-bottom: 4px; padding: 0 8px; max-width: 14rem; border: 1px solid #cbd5e1; border-radius: 6px; background: var(--card); color: var(--fg); cursor: pointer; }
main { padding: 16px 28px 28px; }
.sf-controls { display: flex; flex-wrap: wrap; gap: 15px 20px; align-items: flex-end; margin-bottom: 16px; }
.sf-control { display: flex; flex-direction: column; gap: 5px; max-width: 100%; }
.sf-control label { font-size: .8rem; font-weight: 600; color: var(--muted); text-transform: uppercase; letter-spacing: .03em; }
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
.sf-plots.sf-single { grid-template-columns: minmax(0, calc(var(--sf-w) * 1.4)); }
.sf-plot { position: relative; margin: 0; padding: 8px; background: var(--card); border: 1px solid var(--line); border-radius: 10px; }
.sf-plot svg { display: block; width: 100%; height: auto; }
.sf-actions { position: absolute; top: 8px; right: 8px; display: flex; gap: 4px; opacity: 0; transition: opacity .15s; z-index: 2; }
.sf-plot:hover .sf-actions, .sf-actions:focus-within { opacity: 1; }
.sf-act, .sf-plot .sf-dl { font: inherit; font-size: .74rem; padding: 3px 7px; border: 1px solid var(--line); border-radius: 6px; background: rgba(255,255,255,.94); color: var(--muted); cursor: pointer; box-shadow: 0 1px 3px rgba(0,0,0,.06); white-space: nowrap; }
.sf-act:hover, .sf-plot .sf-dl:hover { color: var(--fg); border-color: #cbd5e1; background: #ffffff; }
.sf-empty { color: var(--muted); padding: 40px 0; }
footer { padding: 0 28px 20px; color: var(--muted); font-size: .75rem; }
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
  var views = [], tabButtons = [], active = 0, hashTimer = null;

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

  function buildView(tab, index) {
    var section = el("section", "sf-view");
    section.id = "sf-view-" + index;
    section.setAttribute("role", "tabpanel");
    if (tab.description) section.appendChild(el("p", "sf-desc", tab.description));
    var controls = el("div", "sf-controls"), widgets = [];
    var sliderSet = new Set(tab.sliders || []);
    tab.keys.slice(0, tab.dropdowns).forEach(function (key, level) {
      var isSlider = sliderSet.has(key);
      var box = el("div", isSlider ? "sf-control sf-control-slider" : "sf-control"), id = "sf-" + index + "-" + level;
      var label = el("label", null, key); label.htmlFor = id;
      var prev = el("button", null, "\u2039"), next = el("button", null, "\u203a");
      prev.type = next.type = "button"; prev.title = "Previous " + key; next.title = "Next " + key;

      if (isSlider) {
        var topRow = el("div", "sf-label-row"), valOut = el("output", "sf-val", "");
        valOut.htmlFor = id;
        topRow.append(label, valOut);
        var wrap = el("div", "sf-slider"), range = el("input");
        range.type = "range"; range.id = id; range.min = "0"; range.max = "0"; range.step = "1"; range.value = "0";
        var w = { kind: "slider", input: range, val: valOut, prev: prev, next: next, opts: [] };
        range.addEventListener("input", function () {
          var idx = parseInt(range.value, 10) || 0;
          if (w.opts[idx] !== undefined) { view.sel[level] = w.opts[idx]; refresh(view, level + 1, true); }
        });
        range.addEventListener("change", function () { flushHash(); });
        [[prev, -1], [next, 1]].forEach(function (pair) {
          pair[0].addEventListener("click", function () {
            var i = (parseInt(range.value, 10) || 0) + pair[1];
            if (i >= 0 && i < w.opts.length) {
              range.value = String(i); view.sel[level] = w.opts[i]; refresh(view, level + 1, false);
            }
          });
        });
        wrap.append(prev, range, next); box.append(topRow, wrap); controls.appendChild(box);
        widgets.push(w);
      } else {
        var picker = el("div", "sf-picker"), select = el("select");
        select.id = id;
        var wSel = { kind: "select", input: select, prev: prev, next: next, opts: [] };
        select.addEventListener("change", function () { view.sel[level] = select.value; refresh(view, level + 1, false); });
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
    if (widgets.length) section.appendChild(controls);
    var status = el("p", "sf-status"), plots = el("div", "sf-plots");
    plots.style.setProperty("--sf-w", tab.plotWidth + "px");
    if (tab.columns) plots.style.gridTemplateColumns = "repeat(" + tab.columns + ", minmax(0, 1fr))";
    section.append(status, plots);
    main.appendChild(section);
    var view = { tab: tab, section: section, widgets: widgets, status: status, plots: plots, sel: [], ready: false };
    return view;
  }

  function refresh(view, fromLevel, deferHash) {
    var tab = view.tab, m = tab.dropdowns;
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
        w.val.textContent = opts.length ? view.sel[i] : "";
        w.input.title = opts.length > 1 ? (opts[0] + " \u2026 " + opts[opts.length - 1] + " (" + opts.length + " values)") : (opts[0] || "");
      } else {
        w.input.replaceChildren.apply(w.input, opts.map(function (o) { return new Option(o, o); }));
        w.input.value = view.sel[i];
      }
    }
    view.sel.length = m;
    view.widgets.forEach(function (w, idx) {
      if (w.kind === "slider") w.val.textContent = w.opts.length ? view.sel[idx] : "";
      var curIdx = w.kind === "slider" ? (parseInt(w.input.value, 10) || 0) : w.input.selectedIndex;
      w.prev.disabled = curIdx <= 0;
      w.next.disabled = curIdx >= w.opts.length - 1;
    });
    var shown = tab.panels.filter(function (p) { return prefixMatches(p, view.sel, m); });
    // Plots render synchronously when their SVG is plain or already decoded;
    // compressed panels are decoded first. The token drops stale renders when
    // the selection changes again (e.g. slider scrubbing) before decoding ends.
    var token = view.token = (view.token || 0) + 1;
    SF.withSvgs(shown, function (svgs) {
      if (view.token === token) renderPlots(view, shown, svgs);
    }, function (err) {
      if (view.token !== token) return;
      view.plots.replaceChildren(el("p", "sf-empty", "Could not load plots: " + (err && err.message || err)));
    });
    view.status.textContent = m < tab.keys.length ? shown.length + (shown.length === 1 ? " plot" : " plots") : "";
    view.status.hidden = !view.status.textContent;
    if (deferHash) {
      clearTimeout(hashTimer);
      hashTimer = setTimeout(writeHash, 120);
    } else {
      flushHash();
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
      var base = panelBaseName(tab, p), ttl = panelTitle(tab, p);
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
      fig.appendChild(bar);
      fig.addEventListener("dblclick", function (e) {
        if (e.target && e.target.closest && (e.target.closest(".sf-actions") || e.target.closest(".sf-leg-hit"))) return;
        var svgEl = fig.querySelector("svg");
        var focus = svgEl ? SF.focusBoxFromEvent(svgEl, e) : null;
        SF.openLightbox(svg, ttl, focus, base);
      });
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
    view.tab.keys.slice(0, view.tab.dropdowns).forEach(function (k, i) { params.set(k, view.sel[i]); });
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

  function activate(index) {
    active = index;
    views.forEach(function (v, i) { v.section.hidden = i !== index; });
    tabButtons.forEach(function (b, i) { b.setAttribute("aria-selected", String(i === index)); b.tabIndex = i === index ? 0 : -1; });
    if (tabJump) tabJump.value = String(index);
    var view = views[index];
    if (!view.ready) { view.ready = true; refresh(view, 0); } else { writeHash(); }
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
      var b = el("button", null, tab.name);
      b.type = "button"; b.setAttribute("role", "tab"); b.setAttribute("aria-controls", "sf-view-" + i);
      b.addEventListener("click", function () { activate(i); });
      b.addEventListener("keydown", function (e) {
        var d = e.key === "ArrowRight" ? 1 : e.key === "ArrowLeft" ? -1 : 0;
        if (d) { var j = (i + d + tabButtons.length) % tabButtons.length; activate(j); tabButtons[j].focus(); }
      });
      tabButtons.push(b); nav.appendChild(b);
      tabJump.appendChild(new Option((i + 1) + ". " + tab.name, String(i)));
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
  var params = new URLSearchParams(location.hash.slice(1)), start = 0;
  DATA.tabs.forEach(function (tab, i) { if (tab.name === params.get("tab")) start = i; });
  var startView = views[start];
  if (startView) {
    startView.sel = startView.tab.keys.slice(0, startView.tab.dropdowns).map(function (k) { return params.get(k); });
    activate(start);
  }
})();
"""


_TOOLTIP_CSS = """
svg .sf-hit { cursor: pointer; pointer-events: all; transition: fill-opacity .1s ease; }
svg .sf-hit:hover { fill-opacity: 1; stroke: #ffffff; stroke-width: 1.5; }
svg .sf-mark { cursor: pointer; pointer-events: all; }
svg use.sf-mark { pointer-events: bounding-box; }
svg rect.sf-mark:hover, svg circle.sf-mark:hover, svg polygon.sf-mark:not(.sf-band):hover, svg use.sf-mark:hover { filter: brightness(1.1); }
svg .sf-leg-hit { cursor: pointer; pointer-events: all; transition: fill-opacity .12s; }
svg .sf-leg-hit:hover { fill-opacity: .11; }
svg .sf-series-off { display: none !important; }
svg .sf-series-dim:not(.sf-hit) { opacity: .16 !important; transition: opacity .12s; }
svg [data-sf-leg-txt] { transition: fill-opacity .12s; }
svg [data-sf-leg-txt].sf-leg-off { fill-opacity: .36; text-decoration: line-through; }
svg [data-sf-leg-sw] { transition: opacity .12s; }
svg [data-sf-leg-sw].sf-leg-off { opacity: .25; }
.sf-tooltip {
  position: fixed; left: 0; top: 0; z-index: 9999; pointer-events: none;
  max-width: min(340px, calc(100vw - 24px)); padding: 7px 11px; border-radius: 7px;
  background: rgba(15, 23, 42, .95); color: #f8fafc; border: 1px solid rgba(148, 163, 184, .3);
  box-shadow: 0 10px 24px rgba(0, 0, 0, .34);
  font-family: system-ui, -apple-system, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
  font-size: .8rem; line-height: 1.42; font-variant-numeric: tabular-nums;
  white-space: pre-wrap; word-break: break-word;
}
.sf-tip-hdr {
  display: flex; align-items: center; gap: 6px; font-weight: 650; color: #ffffff;
  margin-bottom: 4px; padding-bottom: 3px; border-bottom: 1px solid rgba(148, 163, 184, .22);
}
.sf-tip-dot { width: 8px; height: 8px; border-radius: 50%; flex-shrink: 0; box-shadow: 0 0 0 1px rgba(255, 255, 255, .45); }
.sf-tip-row { display: flex; justify-content: space-between; align-items: baseline; gap: 14px; }
.sf-tip-srow { display: flex; align-items: baseline; justify-content: space-between; gap: 14px; }
.sf-tip-sname { display: inline-flex; align-items: center; gap: 6px; color: #e2e8f0; }
.sf-tip-sub { padding-left: 14px; font-size: .75rem; color: #cbd5e1; }
.sf-tip-k { color: #cbd5e1; }
.sf-tip-v { font-weight: 600; color: #ffffff; text-align: right; }
.sf-tip-line { color: #f1f5f9; }

/* Full-screen vector Lightbox with pan & zoom */
.sf-lightbox {
  position: fixed; inset: 0; z-index: 9990; display: flex; flex-direction: column;
  background: rgba(15, 23, 42, .88); backdrop-filter: blur(5px); color: #f8fafc;
  font-family: system-ui, -apple-system, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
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
.sf-lb-card svg { display: block; width: min(94vw, calc((100vh - 96px) * var(--lb-w, 16) / var(--lb-h, 10))); height: auto; max-height: calc(100vh - 96px); }
.sf-lb-hint {
  position: absolute; bottom: 12px; left: 50%; transform: translateX(-50%);
  font-size: .74rem; color: #cbd5e1; background: rgba(15, 23, 42, .78); border: 1px solid rgba(148, 163, 184, .24);
  padding: 3px 10px; border-radius: 999px; pointer-events: none;
}
@media print { .sf-tooltip, .sf-lightbox { display: none !important; } }
"""

_SHARED_JS = r"""
(function () {
  "use strict";
  var SVG_NS = "http://www.w3.org/2000/svg";
  var fontEl = document.getElementById("sf-fonts");
  var dataEl = document.getElementById("sf-data");
  var DATA = null;
  var tipsEnabled = true;
  if (dataEl) {
    try { DATA = JSON.parse(dataEl.textContent); } catch (e) {}
    if (DATA && DATA.tooltips === false) tipsEnabled = false;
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
    var css = fontEl && fontEl.textContent.trim();
    if (!css) return rawSvg;
    return rawSvg.replace(/<svg[^>]*>/, function (m) { return m + "<style>" + css + "</style>"; });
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
    lbTitle.textContent = title || "Figure";
    lbCard.style.setProperty("--lb-w", String(sz.w));
    lbCard.style.setProperty("--lb-h", String(sz.h));
    lbCard.innerHTML = prefixLbIds(rawSvg);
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
    lb.hidden = false;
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
  var hoveredLegScope = null, hoveredLegSid = null;

  function findLegHit(node) {
    while (node && node !== document && node !== document.body) {
      if (node.classList && node.classList.contains("sf-leg-hit") && node.hasAttribute("data-sf-leg")) return node;
      node = node.parentNode;
    }
    return null;
  }

  function findPlotScope(node) {
    while (node && node !== document && node !== document.body) {
      if (node.classList && node.classList.contains("sf-plot-scope")) return node;
      node = node.parentNode;
    }
    return null;
  }

  function getLegendState(scopeG) {
    var st = legendStateCache.get(scopeG);
    if (st) return st;
    var legEls = scopeG.querySelectorAll(".sf-leg-hit[data-sf-leg]");
    var allSids = [];
    for (var i = 0; i < legEls.length; i++) {
      var s = legEls[i].getAttribute("data-sf-leg");
      if (s !== null && allSids.indexOf(s) < 0) allSids.push(s);
    }
    st = { hidden: new Set(), allSids: allSids };
    legendStateCache.set(scopeG, st);
    return st;
  }

  function syncLegendScope(scopeG) {
    var st = getLegendState(scopeG);
    var seriesEls = scopeG.querySelectorAll("[data-sf-s]");
    for (var i = 0; i < seriesEls.length; i++) {
      var el = seriesEls[i], sid = el.getAttribute("data-sf-s");
      var isOff = st.hidden.has(sid);
      el.classList.toggle("sf-series-off", isOff);
      var isDim = !isOff && hoveredLegScope === scopeG && hoveredLegSid !== null && sid !== hoveredLegSid && !st.hidden.has(hoveredLegSid);
      el.classList.toggle("sf-series-dim", isDim);
    }
    var txtEls = scopeG.querySelectorAll("[data-sf-leg-txt]");
    for (var j = 0; j < txtEls.length; j++) {
      txtEls[j].classList.toggle("sf-leg-off", st.hidden.has(txtEls[j].getAttribute("data-sf-leg-txt")));
    }
    var swEls = scopeG.querySelectorAll("[data-sf-leg-sw]");
    for (var k = 0; k < swEls.length; k++) {
      swEls[k].classList.toggle("sf-leg-off", st.hidden.has(swEls[k].getAttribute("data-sf-leg-sw")));
    }
  }

  function clearLegendHover() {
    if (hoveredLegScope) {
      var prev = hoveredLegScope;
      hoveredLegScope = null;
      hoveredLegSid = null;
      syncLegendScope(prev);
    }
  }

  function setLegendHover(scopeG, sid) {
    if (hoveredLegScope === scopeG && hoveredLegSid === sid) return;
    if (hoveredLegScope && hoveredLegScope !== scopeG) {
      var old = hoveredLegScope;
      hoveredLegScope = null;
      hoveredLegSid = null;
      syncLegendScope(old);
    }
    hoveredLegScope = scopeG;
    hoveredLegSid = sid;
    syncLegendScope(scopeG);
  }

  function soloLegendSeries(scopeG, sid) {
    var st = getLegendState(scopeG);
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
    syncLegendScope(scopeG);
  }

  document.addEventListener("click", function (e) {
    var leg = findLegHit(e.target);
    if (!leg) return;
    var scopeG = findPlotScope(leg);
    if (!scopeG) return;
    e.stopPropagation();
    hideTip();
    var sid = leg.getAttribute("data-sf-leg");
    if (e.altKey || e.metaKey || e.ctrlKey) {
      soloLegendSeries(scopeG, sid);
      return;
    }
    var st = getLegendState(scopeG);
    if (st.hidden.has(sid)) st.hidden.delete(sid); else st.hidden.add(sid);
    syncLegendScope(scopeG);
  });

  document.addEventListener("dblclick", function (e) {
    var leg = findLegHit(e.target);
    if (!leg) return;
    var scopeG = findPlotScope(leg);
    if (!scopeG) return;
    e.preventDefault();
    e.stopPropagation();
    hideTip();
    soloLegendSeries(scopeG, leg.getAttribute("data-sf-leg"));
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

  function appendKeyValOrLine(parent, line, cls) {
    var sep = line.indexOf(": ");
    if (sep > 0) {
      var row = makeEl("div", cls || "sf-tip-row");
      row.append(makeEl("span", "sf-tip-k", line.slice(0, sep)), makeEl("span", "sf-tip-v", line.slice(sep + 2)));
      parent.appendChild(row);
    } else {
      parent.appendChild(makeEl("div", cls || "sf-tip-line", line));
    }
  }

  function renderSingleTip(target) {
    var text = target.getAttribute("data-sf-tip");
    if (!text) return false;
    var hdr = target.getAttribute("data-sf-h");
    var col = target.getAttribute("data-sf-c");
    tip.replaceChildren();
    tip.style.borderLeft = (!hdr && col) ? ("3.5px solid " + col) : "";
    if (hdr) {
      var hRow = makeEl("div", "sf-tip-hdr");
      if (col) {
        var dot = makeEl("span", "sf-tip-dot");
        dot.style.background = col;
        hRow.appendChild(dot);
      }
      hRow.appendChild(makeEl("span", null, hdr));
      tip.appendChild(hRow);
    }
    text.split("\n").forEach(function (line) { appendKeyValOrLine(tip, line); });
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
      tip.appendChild(makeEl("div", "sf-tip-hdr", first0));
      parsed.forEach(function (p) {
        var main = p.lines[1];
        var sep = main.indexOf(": ");
        var sName = p.hdr || (sep > 0 ? main.slice(0, sep) : ("Series " + (p.idx + 1)));
        var sVal = sep > 0 ? main.slice(sep + 2) : main;
        var row = makeEl("div", "sf-tip-srow");
        var left = makeEl("span", "sf-tip-sname");
        var dot = makeEl("span", "sf-tip-dot");
        dot.style.background = p.col;
        left.append(dot, makeEl("span", null, sName));
        row.append(left, makeEl("span", "sf-tip-v", sVal));
        tip.appendChild(row);
        for (var r = 2; r < p.lines.length; r++) {
          tip.appendChild(makeEl("div", "sf-tip-sub", p.lines[r]));
        }
      });
    } else {
      parsed.forEach(function (p) {
        var row = makeEl("div", "sf-tip-srow");
        var left = makeEl("span", "sf-tip-sname");
        var dot = makeEl("span", "sf-tip-dot");
        dot.style.background = p.col;
        left.append(dot, makeEl("span", null, (p.hdr ? p.hdr + ": " : "") + p.lines.join(" \u00b7 ")));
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

  function handlePointer(clientX, clientY, target) {
    if (lbState.drag && lbState.drag.moved) return;

    // 0. Interactive legend hover highlight
    var legHit = findLegHit(target);
    if (legHit) {
      var legScope = findPlotScope(legHit);
      if (curKey) hideTip();
      if (legScope) setLegendHover(legScope, legHit.getAttribute("data-sf-leg"));
      return;
    }
    if (hoveredLegScope) clearLegendHover();

    if (!tipsEnabled) return;

    // 1. Direct foreground discrete marks (bars, boxes, Gantt tasks, reference lines, scatter dots)
    var direct = findTipEl(target, true);
    if (direct && !direct.classList.contains("sf-series-off")) {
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
              if (lp.el.classList.contains("sf-series-off")) continue;
              var d2 = (lp.cx - loc.x) * (lp.cx - loc.x) + (lp.cy - loc.y) * (lp.cy - loc.y);
              if (d2 < bestD2) { bestD2 = d2; bestP = lp; }
            }
            if (bestP) matched = [bestP];
          } else {
            var bestDx = Infinity, bestTie = Infinity;
            for (var q = 0; q < sc.linePts.length; q++) {
              var lq = sc.linePts[q];
              if (lq.el.classList.contains("sf-series-off")) continue;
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
                  if (cand.el.classList.contains("sf-series-off")) continue;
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
            if (sp.el.classList.contains("sf-series-off")) continue;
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
    if (band && !band.classList.contains("sf-series-off")) {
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


def build_html_page(title: str, css: str, fonts: set[str], body: str, payload: dict[str, Any], js: str) -> str:
    """Assemble a standalone UTF-8 HTML document with inline styles, font faces, JSON data and script."""
    # Escaping "<" keeps "</script>" (and "<!--") inside data from ending the script block.
    data = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")
    safe_title = html.escape(title)
    return (
        "<!DOCTYPE html>\n"
        '<html lang="en">\n<head>\n<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        f'<meta name="generator" content="SvgFlow">\n<title>{safe_title}</title>\n'
        f"<style>{css}{_TOOLTIP_CSS}</style>\n"
        f'<style id="sf-fonts">{font_face_css(fonts)}</style>\n'
        f"</head>\n<body>\n{body}\n"
        f'<script id="sf-data" type="application/json">{data}</script>\n'
        f"<script>{_SHARED_JS}\n{js}</script>\n"
        "</body>\n</html>\n"
    )


class HtmlReport:
    """A single, self-contained interactive HTML page of plots.

    Add one :class:`DataFramePlots` per tab with :meth:`addTab`; the tab bar
    is only shown when there is more than one tab. :meth:`save` writes one
    UTF-8 ``.html`` file with no external dependencies.

    The page keeps the current selection in the URL fragment
    (``page.html#region=EU&product=A``), so links to a specific plot can be
    shared, and each plot has a button to download it as a standalone SVG.
    Fonts registered with :func:`svgflow.register_font` are embedded once for
    the whole page.
    """

    def __init__(self, title: str, *, description: str | None = None, footer: str | None = "Generated with SvgFlow", tooltips: bool = True) -> None:
        """Create an empty report with a page ``title`` and optional ``description`` text."""
        self.title, self.description, self.footer = title, description, footer
        self.tooltips = bool(tooltips)
        self._tabs: list[tuple[str, DataFramePlots]] = []

    def addTab(self, plots: DataFramePlots, name: str | None = None) -> "HtmlReport":
        """Append a tab; ``name`` defaults to ``plots.name`` or ``"Table N"``. Returns ``self``."""
        if not isinstance(plots, DataFramePlots):
            raise TypeError("addTab expects a DataFramePlots instance")
        name = name or plots.name or f"Table {len(self._tabs) + 1}"
        if any(name == existing for existing, _ in self._tabs):
            raise ValueError(f"duplicate tab name {name!r}")
        self._tabs.append((name, plots))
        return self

    def _payload(self, compress: bool = False) -> tuple[dict[str, Any], set[str]]:
        """Render every tab into the JSON structure consumed by the page script."""
        tabs, fonts = [], set()
        for t, (name, plots) in enumerate(self._tabs):
            panels = []
            for p, panel in enumerate(plots.panels()):
                svg, used = panel.canvas._svgDocument(embed_fonts=False)
                fonts |= used
                panels.append({"k": list(panel.labels), **svg_field(uniquify_svg_ids(svg, f"t{t}p{p}"), compress)})
            tabs.append({
                "name": name,
                "description": plots.description,
                "keys": [str(k) for k in plots.keys],
                "dropdowns": plots.dropdowns,
                "sliders": [str(k) for k in plots.sliders],
                "columns": plots.columns,
                "plotWidth": plots.width,
                "panels": panels,
            })
        return {"title": self.title, "tooltips": self.tooltips, "tabs": tabs}, fonts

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
            raise ValueError("the report has no tabs; call addTab first")
        payload, fonts = self._payload(compress)
        title = html.escape(self.title)
        desc = f'\n<p class="sf-desc">{html.escape(self.description)}</p>' if self.description else ""
        footer = f"\n<footer>{html.escape(self.footer)}</footer>" if self.footer else ""
        body = (
            f"<header>\n<h1>{title}</h1>{desc}\n</header>\n"
            '<nav class="sf-tabbar" id="sf-tabbar" hidden>'
            '<button type="button" class="sf-tab-arrow" id="sf-tab-left" title="Scroll tabs left" hidden>\u2039</button>'
            '<div class="sf-tabs" id="sf-tabs" role="tablist"></div>'
            '<button type="button" class="sf-tab-arrow" id="sf-tab-right" title="Scroll tabs right" hidden>\u203a</button>'
            '<select class="sf-tab-jump" id="sf-tab-jump" aria-label="Jump to tab" title="Jump to tab" hidden></select>'
            "</nav>\n"
            '<main id="sf-main"></main>'
            f"{footer}"
        )
        return build_html_page(self.title, _CSS, fonts, body, payload, _JS)

    def save(self, filename: str | os.PathLike[str], *, compress: bool = True) -> None:
        """Write :meth:`toHtml` to a UTF-8 file (parent directories must exist).

        Plots are gzip-compressed unless ``compress=False``; see :meth:`toHtml`.
        """
        with open(filename, "w", encoding="utf-8") as f:
            f.write(self.toHtml(compress=compress))
