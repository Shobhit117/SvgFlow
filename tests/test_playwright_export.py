"""Tests for the optional Playwright export engine and standalone KaTeX SVG hydration."""

from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET

from svgflow import Flow, FlowStyle, HtmlReport, Plot, PlotStyle, Presentation
from svgflow.playwright_export import (
    _chromium_browser,
    _resolve_slide_output_paths,
    has_playwright,
    resolve_export_backend,
)


class _FakeLocator:
    """Minimal Playwright Locator stub recording screenshot invocations."""

    def __init__(self, page: "_FakePage", selector: str) -> None:
        self.page = page
        self.selector = selector

    def screenshot(self, *, path: str, omit_background: bool = False) -> bytes:
        data = b"\x89PNG\r\n\x1a\nFAKEPNG"
        Path(path).write_bytes(data)
        self.page.screenshots.append((self.selector, path, omit_background))
        return data


class _FakePage:
    """Minimal Playwright Page stub simulating KaTeX hydration, screenshots, and PDF output."""

    def __init__(self, viewport: dict[str, int], device_scale_factor: float) -> None:
        self.viewport = viewport
        self.device_scale_factor = device_scale_factor
        self.html = ""
        self.media: str | None = None
        self.eval_calls: list[tuple[str, object]] = []
        self.screenshots: list[tuple[str, str, bool]] = []
        self.pdfs: list[dict[str, object]] = []

    def set_content(self, html: str, *, wait_until: str = "load") -> None:
        self.html = html

    def emulate_media(self, *, media: str) -> None:
        self.media = media

    def locator(self, selector: str) -> _FakeLocator:
        return _FakeLocator(self, selector)

    def screenshot(self, *, path: str, full_page: bool = False) -> bytes:
        data = b"\x89PNG\r\n\x1a\nFULLPAGE"
        Path(path).write_bytes(data)
        self.screenshots.append(("__page__" if full_page else "__viewport__", path, False))
        return data

    def pdf(self, **kwargs: object) -> bytes:
        data = b"%PDF-1.7\n%FAKEPDF\n%%EOF\n"
        path = kwargs.get("path")
        if path:
            Path(str(path)).write_bytes(data)
        self.pdfs.append(dict(kwargs))
        return data

    def evaluate(self, script: str, arg: object = None) -> object:
        self.eval_calls.append((script, arg))
        if "document.fonts" in script:
            return True
        if ".sf-pw-svg-host" in script:
            # Extract each mounted <svg ...>...</svg> inside .sf-pw-svg-host and simulate KaTeX HTML hydration!
            import re

            hosts = re.findall(
                r'<div class="sf-pw-svg-host"[^>]*>(.*?)</div>\s*(?=<div class="sf-pw-svg-host"|<script|</body>)',
                self.html,
                flags=re.S,
            )
            hydrated: list[str] = []
            for h in hosts:
                m_svg = re.search(r"<svg\b.*</svg>", h, flags=re.S)
                if not m_svg:
                    hydrated.append("")
                    continue
                svg_s = m_svg.group(0)
                svg_s = re.sub(
                    r'<span class="sf-math([^"]*)"([^>]*)data-sf-tex="([^"]*)"([^>]*)>.*?</span>',
                    lambda m: (
                        f'<span class="sf-math{m.group(1)}" data-sf-katex="1">'
                        f'<span class="katex"><span class="katex-html">{m.group(3)}</span></span></span>'
                    ),
                    svg_s,
                    flags=re.S,
                )
                hydrated.append(svg_s)
            return hydrated
        if ".sf-slide" in script and "length" in script:
            import json
            import re

            m_data = re.search(r'<script id="sf-data"[^>]*>(.*?)</script>', self.html, flags=re.S)
            if m_data:
                payload = json.loads(m_data.group(1))
                return len(payload.get("slides", ()))
            return 1
        return None


class _FakeBrowser:
    """Minimal Playwright Browser stub recording created pages."""

    def __init__(self) -> None:
        self.pages: list[_FakePage] = []

    def new_page(self, *, viewport: dict[str, int], device_scale_factor: float = 1.0) -> _FakePage:
        p = _FakePage(viewport=viewport, device_scale_factor=device_scale_factor)
        self.pages.append(p)
        return p

    def close(self) -> None:
        pass


class PlaywrightExportTests(unittest.TestCase):
    """Verify standalone KaTeX SVG hydration and Playwright PNG/PDF exports."""

    def setUp(self) -> None:
        self.last_browser: _FakeBrowser | None = None

    @contextmanager
    def _mock_browser(self):
        browser = _FakeBrowser()
        self.last_browser = browser
        with patch("svgflow.playwright_export._chromium_browser") as mock_cm:
            @contextmanager
            def _cm():
                yield browser

            mock_cm.side_effect = _cm
            yield browser

    def test_backend_resolution_and_missing_playwright_error(self) -> None:
        self.assertEqual(resolve_export_backend("inkscape", export_type="pdf"), "inkscape")
        self.assertEqual(resolve_export_backend("playwright", export_type="pdf"), "playwright")
        self.assertEqual(resolve_export_backend("auto", export_type="svg"), "playwright")
        with self.assertRaises(ValueError):
            resolve_export_backend("unknown", export_type="png")  # type: ignore[arg-type]

        if not has_playwright():
            p = Plot(240, 360, background="white")
            p.easyAxes(directed=False)
            p.addPlot([0, 1], [0, 1])
            p.addTitle(r"Math $S^* = \mu + z\sigma$")
            with self.assertRaises(RuntimeError) as ctx:
                p.toSvg(katex=True)
            self.assertIn("svgflow[playwright]", str(ctx.exception))

    def test_math_free_katex_svg_skips_playwright_entirely(self) -> None:
        p = Plot(240, 360, background="white")
        p.easyAxes(directed=False)
        p.addPlot([0, 1, 2], [1, 3, 2], label="plain series")
        p.addTitle("Plain Title ($140K to $235K)")
        p.addLegend()
        with patch("svgflow.playwright_export._chromium_browser") as mock_cm:
            svg = p.toSvg(katex=True)
            mock_cm.assert_not_called()
        ET.fromstring(svg)
        self.assertNotIn("<foreignObject", svg)

    def test_standalone_katex_svg_on_plot_and_flow(self) -> None:
        p = Plot(280, 460, background="white")
        p.easyAxes(directed=False, grid=True)
        p.addPlot([0, 1, 2], [1, 4, 9], label=r"$\mathcal{O}(n^2)$")
        p.addAxisLabels(r"Step $t$", r"Cost $J(\theta_t)$")
        p.addTitle(r"Convergence $\mathbb{E}[\|\theta_t - \theta^*\|_2^2]$")
        p.addLegend()

        f = Flow(style=FlowStyle.theme("ocean"), background="white")
        f.addRow([("a", r"Prior $\pi(\theta)$"), ("b", r"Posterior $p(\theta \mid \mathcal{D})$")], edge_labels=[r"$\mathcal{L}$"])

        with self._mock_browser() as browser:
            plot_svg = p.toSvg(katex=True)
            with tempfile.TemporaryDirectory() as tmp:
                flow_svg_path = Path(tmp) / "flow_katex.svg"
                f.save(flow_svg_path, katex=True)
                flow_svg = flow_svg_path.read_text(encoding="utf-8")

                exp_svg_path = Path(tmp) / "exported_katex.svg"
                f.export(exp_svg_path, "svg", backend="playwright")
                exp_svg = exp_svg_path.read_text(encoding="utf-8")

        self.assertEqual(len(browser.pages), 3)
        for svg_doc in (plot_svg, flow_svg, exp_svg):
            ET.fromstring(svg_doc)
            self.assertIn("<foreignObject", svg_doc)
            self.assertIn('class="katex"', svg_doc)
            self.assertIn("data:font/woff2;base64,", svg_doc)
            self.assertNotIn("data-sf-tex=", svg_doc)

        # Selective KaTeX font subsetting: \mathbb & \mathcal pull in AMS and Caligraphic WOFF2
        self.assertIn("KaTeX_AMS", plot_svg)
        self.assertIn("KaTeX_Caligraphic", plot_svg)

    def test_canvas_playwright_png_and_pdf_export(self) -> None:
        f_trans = Flow(style=FlowStyle.theme("ocean"))  # transparent default background
        f_trans.addRow(["A", r"B ($\alpha$)"])

        f_white = Flow(style=FlowStyle.theme("ocean"), background="white")
        f_white.addRow(["A", r"B ($\beta$)"])

        with self._mock_browser() as browser, tempfile.TemporaryDirectory() as tmp:
            png_trans = Path(tmp) / "trans.png"
            png_white = Path(tmp) / "white.png"
            pdf_out = Path(tmp) / "flow.pdf"

            f_trans.export(png_trans, "png", dpi=288, backend="playwright")
            f_white.export(png_white, "png", dpi=192, backend="playwright")
            f_white.export(pdf_out, "pdf", backend="playwright")

            self.assertTrue(png_trans.is_file())
            self.assertTrue(png_white.is_file())
            self.assertTrue(pdf_out.read_bytes().startswith(b"%PDF-"))

        self.assertAlmostEqual(browser.pages[0].device_scale_factor, 3.0)
        self.assertTrue(browser.pages[0].screenshots[0][2])   # omit_background=True for transparent Flow
        self.assertFalse(browser.pages[1].screenshots[0][2])  # omit_background=False for white Flow
        self.assertEqual(browser.pages[2].media, "print")
        self.assertTrue(browser.pages[2].pdfs[0]["prefer_css_page_size"])

    def test_html_report_print_css_and_playwright_export(self) -> None:
        rep = HtmlReport("Quarterly Report", theme="ocean", numbering="section")
        rep.addTab(name="Summary")
        rep.addSection("Overview")
        rep.addKpis([("98.4%", "Fill Rate", "+1.1 pp", "positive")])
        rep.addText(r"Optimal policy **$S^* = \mu + z\sigma$** via `Flow.addDag`.")
        rep.addTab(name="Appendix")
        rep.addSection("Details")
        rep.addTable({"SKU": ["A", "B"], "Cost": [10, 20]}, lines="booktabs", max_height=240)

        html_out = rep.toHtml(compress=False)
        self.assertIn("print-color-adjust: exact", html_out)
        self.assertIn(".sf-table-wrap { max-height: none !important;", html_out)

        with self._mock_browser() as browser, tempfile.TemporaryDirectory() as tmp:
            pdf_p = Path(tmp) / "report.pdf"
            png_p = Path(tmp) / "report.png"
            rep.export(pdf_p)  # inferred 'pdf'
            rep.export(png_p, dpi=192)  # inferred 'png'
            self.assertTrue(pdf_p.read_bytes().startswith(b"%PDF-"))
            self.assertTrue(png_p.read_bytes().startswith(b"\x89PNG"))
            with self.assertRaises(ValueError):
                rep.export(Path(tmp) / "report.unknown")

        self.assertEqual(browser.pages[0].media, "print")
        self.assertEqual(browser.pages[0].pdfs[0]["format"], "A4")
        self.assertEqual(browser.pages[1].screenshots[0][0], "__page__")

    def test_presentation_playwright_pdf_png_and_standalone_katex_svgs(self) -> None:
        deck = Presentation("Architecture Review", theme="ocean")
        deck.addTitleSlide(subtitle=r" Frontier $\alpha = 0.99$")
        s = deck.addSlide(r"Pipeline ($\theta^*$)", rows=1, cols=1)
        s.addEquation(r"\theta^* = \arg\min_\theta \mathcal{L}(\theta)", card=True)

        # Default backend='inkscape' still rejects non-PDF export types:
        with self.assertRaises(ValueError):
            deck.export("out.png", export_type="png")

        with self._mock_browser() as browser, tempfile.TemporaryDirectory() as tmp:
            pdf_p = Path(tmp) / "deck.pdf"
            png_base = Path(tmp) / "slide.png"
            svg_dir = Path(tmp) / "svg_slides"

            pdf_paths = deck.export(pdf_p, "pdf", backend="playwright")
            png_paths = deck.export(png_base, "png", dpi=192, backend="playwright")
            svg_paths = deck.export(svg_dir, "svg", backend="playwright")

            self.assertEqual(pdf_paths, [str(pdf_p)])
            self.assertTrue(pdf_p.read_bytes().startswith(b"%PDF-"))

            assert png_paths is not None and len(png_paths) == 2
            self.assertTrue(png_paths[0].endswith("slide_01.png"))
            self.assertTrue(png_paths[1].endswith("slide_02.png"))
            self.assertTrue(Path(png_paths[0]).is_file())
            self.assertTrue(Path(png_paths[1]).is_file())

            assert svg_paths is not None and len(svg_paths) == 2
            for sp in svg_paths:
                txt = Path(sp).read_text(encoding="utf-8")
                ET.fromstring(txt)
                self.assertIn('class="katex"', txt)
                self.assertIn("data:font/woff2;base64,", txt)

        self.assertEqual(len(_resolve_slide_output_paths("single.png", 1, "png")), 1)


if __name__ == "__main__":
    unittest.main()
