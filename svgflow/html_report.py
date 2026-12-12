"""Self-contained interactive HTML pages of SVG plots.

:class:`HtmlReport` writes **one** HTML file with every plot embedded as inline
SVG, a small amount of inline CSS and vanilla JavaScript: no external
scripts, stylesheets, fonts or images, so the file can be e-mailed, archived
or opened offline. Each tab holds one :class:`~svgflow.DataFramePlots`; its
leading key columns become hierarchical drop-down menus.
"""

from __future__ import annotations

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
.sf-plot .sf-dl { position: absolute; top: 8px; right: 8px; font: inherit; font-size: .75rem; padding: 3px 8px; border: 1px solid var(--line); border-radius: 6px; background: var(--card); color: var(--muted); cursor: pointer; opacity: 0; transition: opacity .15s; }
.sf-plot:hover .sf-dl, .sf-plot .sf-dl:focus { opacity: 1; }
.sf-empty { color: var(--muted); padding: 40px 0; }
footer { padding: 0 28px 20px; color: var(--muted); font-size: .75rem; }
"""

_JS = r"""
(function () {
  "use strict";
  var DATA = JSON.parse(document.getElementById("sf-data").textContent);
  var fontEl = document.getElementById("sf-fonts");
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
  function download(tab, panel) {
    var svg = panel.s;
    if (fontEl && fontEl.textContent.trim()) {
      svg = svg.replace(/<svg[^>]*>/, function (m) { return m + "<style>" + fontEl.textContent + "</style>"; });
    }
    var name = [tab.name].concat(panel.k).join("_").replace(/[^\w.-]+/g, "_").replace(/^_+|_+$/g, "") || "plot";
    var a = el("a");
    a.href = URL.createObjectURL(new Blob([svg], { type: "image/svg+xml" }));
    a.download = name + ".svg";
    document.body.appendChild(a); a.click(); a.remove();
    setTimeout(function () { URL.revokeObjectURL(a.href); }, 1000);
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
    view.plots.replaceChildren();
    view.plots.classList.toggle("sf-single", shown.length === 1 && !tab.columns);
    shown.forEach(function (p) {
      var fig = el("figure", "sf-plot");
      fig.innerHTML = p.s;
      var dl = el("button", "sf-dl", "\u2913 SVG"); dl.type = "button"; dl.title = "Download this plot as SVG";
      dl.addEventListener("click", function () { download(tab, p); });
      fig.appendChild(dl);
      view.plots.appendChild(fig);
    });
    if (!shown.length) view.plots.appendChild(el("p", "sf-empty", "No plots for this selection."));
    view.status.textContent = m < tab.keys.length ? shown.length + (shown.length === 1 ? " plot" : " plots") : "";
    view.status.hidden = !view.status.textContent;
    if (deferHash) {
      clearTimeout(hashTimer);
      hashTimer = setTimeout(writeHash, 120);
    } else {
      flushHash();
    }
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
        f"<style>{css}</style>\n"
        f'<style id="sf-fonts">{font_face_css(fonts)}</style>\n'
        f"</head>\n<body>\n{body}\n"
        f'<script id="sf-data" type="application/json">{data}</script>\n'
        f"<script>{js}</script>\n"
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

    def __init__(self, title: str, *, description: str | None = None, footer: str | None = "Generated with SvgFlow") -> None:
        """Create an empty report with a page ``title`` and optional ``description`` text."""
        self.title, self.description, self.footer = title, description, footer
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

    def _payload(self) -> tuple[dict[str, Any], set[str]]:
        """Render every tab into the JSON structure consumed by the page script."""
        tabs, fonts = [], set()
        for t, (name, plots) in enumerate(self._tabs):
            panels = []
            for p, panel in enumerate(plots.panels()):
                svg, used = panel.canvas._svgDocument(embed_fonts=False)
                fonts |= used
                panels.append({"k": list(panel.labels), "s": uniquify_svg_ids(svg, f"t{t}p{p}")})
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
        return {"title": self.title, "tabs": tabs}, fonts

    def toHtml(self) -> str:
        """Return the complete HTML document as a string."""
        if not self._tabs:
            raise ValueError("the report has no tabs; call addTab first")
        payload, fonts = self._payload()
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

    def save(self, filename: str | os.PathLike[str]) -> None:
        """Write :meth:`toHtml` to a UTF-8 file (parent directories must exist)."""
        with open(filename, "w", encoding="utf-8") as f:
            f.write(self.toHtml())
