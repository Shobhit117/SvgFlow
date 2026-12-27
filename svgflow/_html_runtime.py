"""Shared single-file HTML/CSS/JS runtime, gzip payload packing, and font/KaTeX hydration."""

from __future__ import annotations

import base64
import gzip
import html
import json
from typing import Any, Sequence

from .canvas import font_face_css
from .katex_bundle import build_katex_css, load_katex_js
from .text_metrics import get_font

_SYSTEM_FONT_STACK = 'system-ui, -apple-system, "Segoe UI", Roboto, Helvetica, Arial, sans-serif'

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
.sf-tooltip code.sf-code { background: rgba(255, 255, 255, .13); border-color: rgba(148, 163, 184, .32); color: #f8fafc; }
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
  border-radius: 8px; overflow: hidden; box-shadow: 0 20px 50px rgba(0, 0, 0, .5); background: var(--lb-bg, #ffffff);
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
  var mdEnabled = false;
  if (dataEl) {
    try { DATA = JSON.parse(dataEl.textContent); } catch (e) {}
    if (DATA && DATA.tooltips === false) tipsEnabled = false;
    if (DATA && DATA.markdown === true) mdEnabled = true;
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

  function appendInlineEmphasisDom(parent, s, doc) {
    if (!s) return;
    if (!mdEnabled || s.indexOf("*") < 0) {
      parent.appendChild(doc.createTextNode(s));
      return;
    }
    var buf = "", i = 0, n = s.length;
    function flush() { if (buf) { parent.appendChild(doc.createTextNode(buf)); buf = ""; } }
    while (i < n) {
      if (s.charAt(i) === "\\" && i + 1 < n && s.charAt(i + 1) === "*") { buf += "*"; i += 2; continue; }
      if (s.charAt(i) === "*") {
        var k = i;
        while (k < n && s.charAt(k) === "*") k++;
        var rl = k - i;
        var canO = (rl >= 1 && rl <= 3) && k < n && !/\s/.test(s.charAt(k));
        if (canO && rl === 1 && i > 0 && /[0-9A-Za-z]/.test(s.charAt(i - 1))) canO = false;
        if (canO) {
          var delim = rl === 3 ? "***" : (rl === 2 ? "**" : "*");
          var pos = k, closeIdx = -1;
          while (pos < n) {
            var cand = s.indexOf(delim, pos);
            if (cand < 0 || s.slice(k, cand).indexOf("\n\n") >= 0) break;
            var bs = 0, b = cand - 1;
            while (b >= 0 && s.charAt(b) === "\\") { bs++; b--; }
            if (bs % 2 === 1 || cand <= k || /\s/.test(s.charAt(cand - 1)) || s.charAt(cand - 1) === "*") { pos = cand + 1; continue; }
            var aft = cand + rl;
            if (rl === 1 && aft < n && (s.charAt(aft) === "*" || /[0-9A-Za-z]/.test(s.charAt(aft)))) { pos = cand + 1; continue; }
            closeIdx = cand; break;
          }
          if (closeIdx >= 0) {
            flush();
            var outer = doc.createElement(rl >= 2 ? "strong" : "em");
            var host = outer;
            if (rl === 3) { var em = doc.createElement("em"); outer.appendChild(em); host = em; }
            appendInlineEmphasisDom(host, s.slice(k, closeIdx), doc);
            parent.appendChild(outer);
            i = closeIdx + rl;
            continue;
          }
        }
        buf += s.slice(i, k); i = k; continue;
      }
      buf += s.charAt(i); i++;
    }
    flush();
  }

  function setRichText(node, text, targetDoc) {
    if (!node) return;
    var s = text == null ? "" : String(text);
    var doc = targetDoc || node.ownerDocument || document;
    var hasKatex = typeof window.katex !== "undefined" && (s.indexOf("$") >= 0 || s.indexOf("\\(") >= 0 || s.indexOf("\\[") >= 0);
    var hasMd = mdEnabled && (s.indexOf("`") >= 0 || s.indexOf("*") >= 0);
    if (!s || (!hasKatex && !hasMd)) {
      node.textContent = s;
      return;
    }
    if (!hasMd) {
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
          sp.innerHTML = window.katex.renderToString(seg.t, { displayMode: seg.d, output: "html", throwOnError: false, strict: "ignore" });
        } catch (err) {
          sp.textContent = seg.d ? ("$$" + seg.t + "$$") : ("$" + seg.t + "$");
        }
        node.appendChild(sp);
      }
      return;
    }
    // Split backtick code spans first when mdEnabled, then tokenize math + emphasis on non-code chunks
    node.replaceChildren();
    var posC = 0, nC = s.length, plainBuf = "";
    function flushPlain() {
      if (!plainBuf) return;
      if (hasKatex) {
        var tk = tokenizeMathJs(plainBuf);
        for (var m = 0; m < tk.segs.length; m++) {
          var g = tk.segs[m];
          if (!g.m) { appendInlineEmphasisDom(node, g.t, doc); continue; }
          var spM = doc.createElement("span");
          spM.className = g.d ? "sf-math sf-math-disp" : "sf-math";
          try {
            spM.innerHTML = window.katex.renderToString(g.t, { displayMode: g.d, output: "html", throwOnError: false, strict: "ignore" });
          } catch (err) {
            spM.textContent = g.d ? ("$$" + g.t + "$$") : ("$" + g.t + "$");
          }
          node.appendChild(spM);
        }
      } else {
        appendInlineEmphasisDom(node, plainBuf, doc);
      }
      plainBuf = "";
    }
    while (posC < nC) {
      if (s.charAt(posC) === "\\" && posC + 1 < nC && s.charAt(posC + 1) === "`") {
        plainBuf += "`"; posC += 2; continue;
      }
      if (s.charAt(posC) === "`") {
        var kc = posC;
        while (kc < nC && s.charAt(kc) === "`") kc++;
        var bl = kc - posC, tgt = s.slice(posC, kc), srch = kc, foundC = -1;
        while (srch < nC) {
          var ci = s.indexOf(tgt, srch);
          if (ci < 0 || s.slice(kc, ci).indexOf("\n\n") >= 0) break;
          var bOk = ci === kc || s.charAt(ci - 1) !== "`";
          var aOk = (ci + bl >= nC) || s.charAt(ci + bl) !== "`";
          if (bOk && aOk) { foundC = ci; break; }
          var sk = ci; while (sk < nC && s.charAt(sk) === "`") sk++; srch = sk;
        }
        if (foundC >= 0) {
          flushPlain();
          var inC = s.slice(kc, foundC);
          if (inC.length >= 2 && inC.charAt(0) === " " && inC.charAt(inC.length - 1) === " " && /\S/.test(inC)) inC = inC.slice(1, -1);
          var codeEl = doc.createElement("code");
          codeEl.className = "sf-code";
          codeEl.textContent = inC;
          node.appendChild(codeEl);
          posC = foundC + bl;
          continue;
        }
        plainBuf += tgt; posC = kc; continue;
      }
      plainBuf += s.charAt(posC); posC++;
    }
    flushPlain();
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
