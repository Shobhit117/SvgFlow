import io
import json
import re
import tarfile
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest.mock import patch

from svgflow import DataFramePlots, HtmlReport, Plot, Presentation, Slide
from svgflow.katex_bundle import (
    approx_math_plain_text,
    build_katex_css,
    format_html_segments,
    has_math_tokens,
    is_katex_vendored,
    katex_version_info,
    load_katex_js,
    split_math_tokens,
    sync_katex,
    vendor_dir,
)


def _extract_payload(html: str) -> dict:
    match = re.search(r'<script id="sf-data" type="application/json">(.*?)</script>', html, re.S)
    assert match is not None
    return json.loads(match.group(1))


class ReferencesSeparateTabTests(unittest.TestCase):
    def test_single_tab_keeps_references_on_same_tab_by_default(self):
        report = HtmlReport("Single-Tab Study")
        report.addReference("r1", "Silver et al. (2017). Inventory Management.")
        report.addSection("Summary")
        report.addText("Base-stock policy {cite:r1}.")

        html = report.toHtml(compress=False)
        data = _extract_payload(html)
        self.assertEqual(len(data["tabs"]), 1)
        blocks = data["tabs"][0]["blocks"]
        self.assertEqual(blocks[-2]["type"], "section")
        self.assertEqual(blocks[-2]["title"], "References")
        self.assertEqual(blocks[-1]["type"], "references")
        self.assertIn('id="sf-bib-1"', blocks[-1]["html"])

    def test_multi_tab_creates_separate_references_tab_by_default(self):
        df = {"x": [1, 2, 3], "y": [10, 20, 30]}
        report = HtmlReport("Multi-Tab Study")
        report.addReferences({
            "croston": ("Croston (1972). Intermittent Demand.", "https://doi.org/10.2307/3007885"),
            "silver": "Silver, Pyke & Thomas (2017). Inventory Management.",
        })

        report.addTab(name="Overview")
        report.addSection("Executive Summary")
        report.addText("See {cite:croston} for intermittent demand.")

        p = Plot(220, 380, x_range=(0, 3), y_range=(0, 35))
        p.easyAxes()
        p.addPlot([1, 2, 3], [10, 20, 30])
        p.addTitle("Baseline {cite:silver}")
        report.addFigure(p, caption="Trajectory {cite:croston}.")

        report.addTab(DataFramePlots(df, keys=[], x="x", y="y"), name="Explorer", caption="Explorer {cite:silver}.")

        # Must be idempotent and never mutate report._tabs across repeated renders:
        user_tab_count = len(report._tabs)
        html1 = report.toHtml(compress=False)
        html2 = report.toHtml(compress=False)
        self.assertEqual(html1, html2)
        self.assertEqual(len(report._tabs), user_tab_count)

        data = _extract_payload(html1)
        self.assertEqual([t["name"] for t in data["tabs"]], ["Overview", "Explorer", "References"])

        # Neither user tab should have auto-appended references blocks:
        for user_tab in data["tabs"][:2]:
            for blk in user_tab.get("blocks", []):
                self.assertNotEqual(blk["type"], "references")

        # Tab 2 is the dedicated References tab (with no_toc on its single heading under toc="auto"):
        ref_tab = data["tabs"][2]
        self.assertEqual(len(ref_tab["blocks"]), 2)
        self.assertEqual(ref_tab["blocks"][0]["type"], "section")
        self.assertEqual(ref_tab["blocks"][0]["title"], "References")
        self.assertTrue(ref_tab["blocks"][0].get("no_toc"))
        self.assertEqual(ref_tab["blocks"][1]["type"], "references")
        self.assertIn('id="sf-bib-1"', ref_tab["blocks"][1]["html"])
        self.assertIn('id="sf-bib-2"', ref_tab["blocks"][1]["html"])

        # Citation links on Tab 0, inline SVG, and Tab 1 caption all target data-sf-tab="2":
        prose_html = data["tabs"][0]["blocks"][1]["html"]
        self.assertIn('data-sf-tab="2"', prose_html)
        fig_svg = data["tabs"][0]["blocks"][2]["s"]
        self.assertIn('data-sf-tab="2"', fig_svg)
        ET.fromstring(fig_svg)
        self.assertIn('data-sf-tab="2"', data["tabs"][1]["caption_html"])

    def test_references_tab_explicit_true_false_and_name_collision(self):
        # references_tab=True forces a separate tab even when there is only 1 content tab:
        rep_force = HtmlReport("Force Separate", references={"k1": "Ref One"}, references_tab=True)
        rep_force.addSection("Only Tab")
        rep_force.addText("Cite {cite:k1}.")
        d_force = _extract_payload(rep_force.toHtml(compress=False))
        self.assertEqual([t["name"] for t in d_force["tabs"]], ["Force Separate", "References"])

        # references_tab=False keeps references at the bottom of the last tab even on multi-tab reports:
        rep_inline = HtmlReport("Force Inline", references={"k1": "Ref One"}, references_tab=False)
        rep_inline.addTab(name="Tab A")
        rep_inline.addText("Cite {cite:k1}.")
        rep_inline.addTab(name="Tab B")
        rep_inline.addText("Conclusion.")
        d_inline = _extract_payload(rep_inline.toHtml(compress=False))
        self.assertEqual([t["name"] for t in d_inline["tabs"]], ["Tab A", "Tab B"])
        self.assertEqual(d_inline["tabs"][1]["blocks"][-1]["type"], "references")

        # Name collision with an existing "References" tab is disambiguated cleanly:
        rep_dup = HtmlReport("Collision", references={"k1": "Ref One"})
        rep_dup.addTab(name="Main")
        rep_dup.addText("Cite {cite:k1}.")
        rep_dup.addTab(name="References")
        rep_dup.addText("Notes about prior literature.")
        d_dup = _extract_payload(rep_dup.toHtml(compress=False))
        self.assertEqual([t["name"] for t in d_dup["tabs"]], ["Main", "References", "References (2)"])


class KatexTokenizerAndBundleTests(unittest.TestCase):
    def test_vendored_katex_assets_and_mit_license_present(self):
        self.assertTrue(is_katex_vendored())
        info = katex_version_info()
        self.assertIn("version", info)
        vdir = vendor_dir()
        self.assertTrue((vdir / "LICENSE").is_file())
        license_txt = (vdir / "LICENSE").read_text(encoding="utf-8")
        self.assertIn("MIT License", license_txt)

        js = load_katex_js()
        self.assertGreater(len(js), 50_000)
        css_default = build_katex_css([r"S^* = \mu + z\sigma"])
        self.assertIn("data:font/woff2;base64,", css_default)
        self.assertNotIn("url(fonts/", css_default)
        # Specialty Fraktur @font-face binary omitted when unused, included when \mathfrak is used:
        self.assertNotIn("@font-face{font-display:block;font-family:KaTeX_Fraktur", css_default)
        css_fraktur = build_katex_css([r"\mathfrak{g} \oplus \mathfrak{h}"])
        self.assertIn("@font-face{font-display:block;font-family:KaTeX_Fraktur", css_fraktur)

    def test_currency_safe_math_tokenizer_and_escapes(self):
        currency_samples = [
            "Savings grew from $140K in Q1 to $235K in Q4.",
            "Range ($100/$200) and $1.42M portfolio impact.",
            "Unit price is $50 or $75 depending on tier.",
            "$235K\nAnnualized holding-cost reduction.",
        ]
        for sample in currency_samples:
            self.assertFalse(has_math_tokens(sample), msg=f"False math positive on: {sample!r}")

        # Escaped \$ unescapes to literal $ without triggering math:
        self.assertFalse(has_math_tokens(r"Literal \$x + y\$ stays plain text."))
        rendered_esc = format_html_segments(r"Cost \$100 and \$x\$", lambda s: s)
        self.assertEqual(rendered_esc, "Cost $100 and $x$")

        # Genuine inline & display math expressions parse accurately:
        mixed = r"Given $q^* = 0.95$ and \(z = 1.645\), solve $$S^* = \mu + z\sigma$$ or \[c_u / (c_u + c_o)\]."
        self.assertTrue(has_math_tokens(mixed))
        segments, found_math = split_math_tokens(mixed)
        self.assertTrue(found_math)
        math_tokens = [("display" if seg.display else "inline", seg.text) for seg in segments if seg.is_math]
        self.assertEqual(
            math_tokens,
            [
                ("inline", "q^* = 0.95"),
                ("inline", "z = 1.645"),
                ("display", r"S^* = \mu + z\sigma"),
                ("display", "c_u / (c_u + c_o)"),
            ],
        )

        # Currency BEFORE inline math in the same sentence must NEVER bridge "$235K ... ($" as math:
        curr_before_math = r"Handles literal currency ($140K to $235K) alongside math ($p < 10^{-4}$)"
        segs_cm, ok_cm = split_math_tokens(curr_before_math)
        self.assertTrue(ok_cm)
        self.assertEqual([s.text for s in segs_cm if s.is_math], ["p < 10^{-4}"])
        plain_joined = "".join(s.text for s in segs_cm if not s.is_math)
        self.assertIn("$140K to $235K", plain_joined)

        bare_curr_before_math = r"Moved from $50 to $75 alongside ($p < 0.05$) and Net $\Delta$ ($)"
        segs_bm, ok_bm = split_math_tokens(bare_curr_before_math)
        self.assertTrue(ok_bm)
        self.assertEqual([s.text for s in segs_bm if s.is_math], ["p < 0.05", r"\Delta"])

    def test_slide_svg_table_renders_katex_cells_and_toc_stays_single_column_when_fitting(self):
        deck = Presentation("Math Table & TOC Deck", theme="ocean", numbering="section")
        deck.addTitleSlide()
        deck.addTocSlide("Outline", show_subsections=True, card=True)
        for idx in range(1, 4):
            deck.addSection(f"Section {idx}")
            deck.addSubsection(f"Topic {idx}.1")
            s = deck.addSlide(f"Slide {idx}")
            if idx == 1:
                s.addTable(
                    {
                        "Policy": ["Base", "Optimal"],
                        r"$\mu_L$ Stock": [140.0, 104.2],
                        r"Net $\Delta$ ($)": [-45000, 240000],
                    },
                    card=True,
                )

        html = deck.toHtml(compress=False)
        data = _extract_payload(html)
        # 6 TOC entries (3 sections + 3 subsections) fit comfortably in 1 column (all share one x):
        toc_svg = data["slides"][1]["s"]
        toc_root = ET.fromstring(toc_svg)
        hit_xs = {
            el.attrib["x"]
            for el in toc_root.iter()
            if el.tag.endswith("rect") and el.attrib.get("class") == "sf-toc-hit"
        }
        self.assertEqual(len(hit_xs), 1)

        # Slide with math table headers emits KaTeX foreignObject spans and bundles KaTeX CSS:
        tbl_slide_svg = data["slides"][2]["s"]
        ET.fromstring(tbl_slide_svg)
        self.assertIn('data-sf-tex="\\mu_L"', tbl_slide_svg)
        self.assertIn('data-sf-tex="\\Delta"', tbl_slide_svg)
        self.assertIn('id="sf-katex-css"', html)

    def test_sync_katex_extracts_synthetic_release_tarball_offline(self):
        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode="w:gz") as tf:
            files = {
                "katex/katex.min.js": b"window.katex={render:function(){}};",
                "katex/katex.min.css": b"@font-face{font-family:KaTeX_Main;src:url(fonts/KaTeX_Main-Regular.woff2) format('woff2')}",
                "katex/LICENSE": b"MIT License\nCopyright (c) KaTeX",
                "katex/fonts/KaTeX_Main-Regular.woff2": b"WOFF2FAKEBYTES",
            }
            for name, payload in files.items():
                ti = tarfile.TarInfo(name=name)
                ti.size = len(payload)
                tf.addfile(ti, io.BytesIO(payload))
        tar_bytes = buf.getvalue()
        release_json = json.dumps({
            "tag_name": "v0.99.0",
            "assets": [
                {"name": "katex.tar.gz", "browser_download_url": "https://example.invalid/katex.tar.gz"},
            ],
        }).encode("utf-8")

        def fake_fetch(url: str, *, accept: str = "*/*") -> bytes:
            if "api.github.com" in url:
                return release_json
            return tar_bytes

        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "katex_vendor"
            with patch("svgflow.katex_bundle._http_get_bytes", side_effect=fake_fetch):
                meta = sync_katex("latest", target_dir=target)
            self.assertEqual(meta["version"], "0.99.0")
            self.assertTrue((target / "katex.min.js.gz").is_file())
            self.assertTrue((target / "katex.min.css.gz").is_file())
            self.assertTrue((target / "LICENSE").is_file())
            self.assertTrue((target / "VERSION.json").is_file())
            self.assertTrue((target / "fonts" / "KaTeX_Main-Regular.woff2").is_file())


class HtmlReportKatexTests(unittest.TestCase):
    def test_report_without_math_does_not_bundle_katex(self):
        report = HtmlReport("Plain Currency Report", description="Saved $140K to $235K in Q4.")
        report.addSection("Financials")
        report.addKpis([("$235K", "Net Savings", "$140K in North + $95K in Coastal", "positive")])
        report.addText("Unit price moved from $50 to $75 across 1,015 SKUs.")
        report.addTable({"Hub": ["North", "Coastal"], "Savings": ["$140,000", "$95,000"]})

        html = report.toHtml(compress=False)
        self.assertNotIn('id="sf-katex-css"', html)
        self.assertNotIn("KaTeX_Main", html)
        self.assertNotIn("__defineSymbol", html)
        self.assertNotIn('<span class="sf-math', json.dumps(_extract_payload(html)))
        self.assertEqual(html.count("</script>"), 2)

    def test_report_bundles_katex_on_demand_and_numbers_equations(self):
        report = HtmlReport(
            "Newsvendor Study",
            description=r" Quantile target $q^* = 0.95$ across hubs",
            numbering="section",
        )
        report.addReference("nv1951", r"Arrow, Harris & Marschak (1951). Optimal inventory policy for $S^*$.")
        report.addSection(r"Critical Fractile ($q^*$)", label="sec:cf")
        report.addKpis([(r"$q^* = 0.95$", r"Target Fractile ($\alpha = 0.05$)")])
        report.addText(
            r"Optimal base stock in {ref:eq:fractile} balances $c_u$ and $c_o$ {cite:nv1951} while saving $140K to $235K:"
        )
        report.addEquation(
            r"F_D(S^*) = \frac{c_u}{c_u + c_o}",
            caption=r"Critical-fractile condition for $S^*$.",
            label="eq:fractile",
        )
        report.addTable(
            {
                "Policy": [r"Gaussian ($\mu + z\sigma$)", r"Exact ($F_D^{-1}(q^*)$)"],
                r"Target $q^*$": ["0.95", "0.95"],
            },
            caption=r"Comparison under {ref:eq:fractile}.",
        )

        html = report.toHtml(compress=False)
        self.assertIn('id="sf-katex-css"', html)
        self.assertIn("data:font/woff2;base64,", html)
        self.assertNotIn("url(fonts/", html)
        # Single-file offline invariants preserved:
        self.assertEqual(html.count("</script>"), 2)
        self.assertNotRegex(html, r"<(script|link|img)[^>]+(src|href)=")

        data = _extract_payload(html)
        self.assertRegex(html, r'<p class="sf-desc">[^<]*<span class="sf-math" data-sf-tex="q\^\* = 0\.95">')
        blocks = data["tabs"][0]["blocks"]
        eq_blk = next(b for b in blocks if b["type"] == "equation")
        self.assertIn("(1.1)", eq_blk["html"])
        self.assertIn("Equation 1.1:", eq_blk["html"])
        self.assertIn('data-sf-display="1"', eq_blk["html"])

        prose_blk = next(b for b in blocks if b["type"] == "text")
        self.assertIn(">Equation 1.1</a>", prose_blk["html"])
        # Currency in the same sentence remained literal:
        self.assertIn("saving $140K to $235K", prose_blk["html"])

    def test_math_false_disables_katex_bundling(self):
        report = HtmlReport("Math Disabled", math=False)
        report.addText(r"Literal $x + y = z$ should stay plain.")
        html = report.toHtml(compress=False)
        self.assertNotIn('id="sf-katex-css"', html)
        self.assertNotIn('<span class="sf-math', json.dumps(_extract_payload(html)))

    def test_katex_in_toc_tooltips_headers_tabs_and_dfp_controls(self):
        from svgflow import DataFramePlots, Flow, Plot

        # 1) Tooltip-only report: math appears ONLY inside a Plot/Flow tooltip, yet KaTeX + needed font subset bundle!
        p_tip = Plot(240, 420, background="white")
        p_tip.easyAxes(directed=False, grid=True)
        p_tip.addScatterPlot([1.0, 2.0], [3.0, 5.0], tooltip=[r"Bound $\mathcal{O}(n^{-1/2})$", r"Budget $140K cap"])
        rep_tip = HtmlReport("Tooltip Math Only")
        rep_tip.addFigure(p_tip)
        html_tip = rep_tip.toHtml(compress=False)
        self.assertIn('id="sf-katex-css"', html_tip)
        self.assertIn("KaTeX_Caligraphic", html_tip)

        # When math=False, tooltip math does NOT bundle KaTeX:
        rep_no = HtmlReport("Tooltip Math Disabled", math=False)
        rep_no.addFigure(p_tip)
        self.assertNotIn('id="sf-katex-css"', rep_no.toHtml(compress=False))

        # 2) TOC, report title, footer, tab names, citation tooltips, and DataFramePlots control labels:
        rep = HtmlReport(
            r"$\mathcal{H}_\infty$ Robustness Report",
            footer=r"Verified at $\alpha = 0.01$",
            toc=True,
            toc_title=r"Index ($\S$)",
            numbering="section",
        )
        rep.addReference("k1", r"pac-Bayes bound $\mathbb{E}[\mathcal{R}(\theta)] \le \epsilon$.")
        rep.addTab(name=r"1. Spectral ($\lambda_{\max}$)")
        rep.addSection(r"Eigenvalue Decay ($\lambda_k \to 0$) {cite:k1}", label="sec:eig")
        rep.addSubsection(r"Tail Quantile ($\mathrm{CVaR}_{0.99}$)")
        dfp = DataFramePlots(
            {"alpha": ["$10^{-3}$", "$10^{-2}$"], "x": [1, 1], "y": [2.0, 4.0]},
            keys=["alpha"],
            sliders=["alpha"],
            x="x",
            y="y",
            labels={"alpha": r"Penalty $\alpha$"},
        )
        rep.addFigure(dfp, caption="Interactive slider with math.")
        html = rep.toHtml(compress=False)
        self.assertIn('id="sf-katex-css"', html)
        self.assertIn("KaTeX_AMS", html)  # from \mathbb in citation tooltip!
        self.assertRegex(html, r'<h1><span class="sf-math" data-sf-tex="\\mathcal\{H\}_\\infty">')
        self.assertRegex(html, r'<footer>[^<]*<span class="sf-math" data-sf-tex="\\alpha = 0\.01">')
        data = _extract_payload(html)
        sec_blk = data["tabs"][0]["blocks"][0]
        self.assertIn("toc_html", sec_blk)
        self.assertIn('class="sf-math"', sec_blk["toc_html"])
        self.assertNotIn("<a ", sec_blk["toc_html"])  # no nested <a> inside <a class="sf-toc-a">!
        self.assertIn("plain_name", data["tabs"][0])
        df_blk = next(b for b in data["tabs"][0]["blocks"] if b["type"] == "df_plots")
        self.assertEqual(df_blk["keyLabels"], [r"Penalty $\alpha$"])
        self.assertIn("keyPlainLabels", df_blk)
        _ = Flow


class PresentationKatexTests(unittest.TestCase):
    def test_presentation_without_math_stays_pure_svg_without_katex(self):
        deck = Presentation("Pure SVG Deck", theme="ocean")
        deck.addTitleSlide(subtitle="Saved $140K to $235K")
        s = deck.addSlide("Summary", rows=1, cols=2)
        s.addBullets(["Portfolio saved $235K across hubs."], row=0, col=0, card=True)
        s.addTextBox("$235K\nAnnual savings", row=0, col=1, card=True, align="center", valign="center")

        html = deck.toHtml(compress=False)
        self.assertNotIn('id="sf-katex-css"', html)
        data = _extract_payload(html)
        for sl in data["slides"]:
            self.assertNotIn("<foreignObject", sl["s"])
            ET.fromstring(sl["s"])

    def test_presentation_inline_and_display_katex_valid_xml_and_bundling(self):
        deck = Presentation("Optimization Talk", theme="ocean")
        deck.addReference("silver", "Silver et al. (2017). Inventory Management.")
        deck.addTitleSlide(r"Base-Stock Policy ($S^*$)", subtitle=r"Target service $q^* = 0.95$")

        s = deck.addSlide(
            r"Critical Fractile & Safety Stock ($\sigma_L$)",
            rows=1,
            cols=2,
            notes=r"Emphasize $\sigma_L = \sqrt{L}\,\sigma_D$ during Q&A.",
        )
        s.addBullets(
            [
                r"Fractile $q^* = c_u / (c_u + c_o)$ in {ref:eq:nv} {cite:silver}",
                (r" Gaussian approximation ($\mu_L, \sigma_L$):", [r"Safety stock $z_{q^*}\sigma_L$", "Saves $235K/yr"]),
            ],
            row=0,
            col=0,
            title=r"Key Properties ($q^*$)",
            card=True,
        )
        s.addEquation(
            [r"S^* = F_D^{-1}(q^*)", r"q^* = \frac{c_u}{c_u + c_o}"],
            row=0,
            col=1,
            title="Optimality",
            caption=r"Exact discrete fractile ($q^*$).",
            label="eq:nv",
            card=True,
        )

        # Both compressed and uncompressed HTML decks must bundle KaTeX and preserve script invariants:
        html_plain = deck.toHtml(compress=False)
        html_gz = deck.toHtml(compress=True)
        for html in (html_plain, html_gz):
            self.assertIn('id="sf-katex-css"', html)
            self.assertEqual(html.count("</script>"), 2)
            self.assertNotRegex(html, r"<(script|link|img)[^>]+(src|href)=")

        data = _extract_payload(html_plain)
        self.assertIn("sf-math", data["slides"][1]["nh"])
        for sl in data["slides"]:
            ET.fromstring(sl["s"])
        self.assertIn("<foreignObject", data["slides"][1]["s"])
        self.assertIn("Equation 1", data["slides"][1]["s"])

        # Embedding a Slide with KaTeX math into an HtmlReport also bundles KaTeX and produces valid XML:
        standalone_slide = Slide(720, 1280, rows=1, cols=1, title=r"Embedded Slide ($\beta$)")
        standalone_slide.addLaTeXBox(r"\hat{\beta} = (X^\top X)^{-1} X^\top y", backend="katex", card=True)
        rep = HtmlReport("Embedded Slide Report")
        rep.addFigure(standalone_slide)
        rep_html = rep.toHtml(compress=False)
        self.assertIn('id="sf-katex-css"', rep_html)
        rep_svg = _extract_payload(rep_html)["tabs"][0]["blocks"][0]["s"]
        ET.fromstring(rep_svg)

    def test_title_slide_header_spacing_sqrt_svg_scoping_and_autofit_regressions(self):
        # 1. Title slide & section divider render KaTeX via <foreignObject> (and measure compact math width):
        compact = approx_math_plain_text(r"Optimal Policy ($F_{D_t^{L+R}}^{-1}(\alpha)$)")
        self.assertLess(len(compact), 28)

        deck = Presentation(
            r"OptiStock Policy ($F_{D_t^{L+R}}^{-1}(\alpha)$)",
            subtitle=r"Service Quantile $\alpha = 0.95$",
            theme="ocean",
        )
        deck.addTitleSlide(meta=r"Confidence $1 - \delta = 0.99$")
        deck.addSection(r"Tail Asymptotics ($\alpha \to 1$)", subtitle=r"Lead-time variance $\sigma_L^2$", divider=True)

        # 2. Content slide with KaTeX in title reserves tall math line-height + generous gap before subtitle:
        s_hdr = deck.addSlide(r"Steady-State Frontier ($\alpha = 0.95$)", subtitle="Pooled SKU Evaluation")
        s_hdr.addBullets(["No math bullet"])

        # 3. Equation slide (non-initial slide!) with \sqrt, wide formula, captioned & uncaptioned labeled equations:
        s_eq = deck.addSlide("King's Formula vs. Exact DDLT", rows=1, cols=2)
        s_eq.addEquation(
            r"S_{\mathrm{King}}(\alpha) = (\mathbb{E}[L]+R)\hat{\mu}_D + \Phi^{-1}(\alpha)\sqrt{(\mathbb{E}[L]+R)\hat{\sigma}_D^2 + \mathrm{Var}(L)\hat{\mu}_D^2}",
            row=0,
            col=0,
            caption=r"Gaussian King's Formula ($S_{\mathrm{King}}$).",
            label="eq:king",
            card=True,
        )
        s_eq.addEquation(
            r"q^* = \frac{c_u}{c_u + c_o}",
            row=0,
            col=1,
            label="eq:fractile",
            card=True,
        )

        html = deck.toHtml(compress=False)
        data = _extract_payload(html)

        # Title slide (index 0) and section divider (index 1) both emit <foreignObject> with sf-math spans:
        title_svg = data["slides"][0]["s"]
        div_svg = data["slides"][1]["s"]
        self.assertEqual(title_svg.count('class="sf-math"'), 3)  # title, subtitle, and meta
        self.assertEqual(div_svg.count('class="sf-math"'), 2)    # section title and subtitle
        ET.fromstring(title_svg)
        ET.fromstring(div_svg)

        # Header spacing on Slide 2 (index 2): subtitle y must clear 1.46 * title_size + 0.36 * subtitle_size
        hdr_svg = data["slides"][2]["s"]
        hdr_root = ET.fromstring(hdr_svg)
        fo_hdr = next(el for el in hdr_root.iter() if el.tag.endswith("foreignObject"))
        fo_y = float(fo_hdr.attrib["y"])
        sub_text = next(
            el for el in hdr_root.iter()
            if el.tag.endswith("text") and (el.text or "") == "Pooled SKU Evaluation"
        )
        m_tr = re.search(r"translate\(([0-9.-]+)\s+([0-9.-]+)\)", sub_text.attrib.get("transform", ""))
        assert m_tr is not None
        sub_y = float(m_tr.group(2))
        tsize = float(s_hdr.slide_style.title_size)
        ssize = float(s_hdr.slide_style.subtitle_size)
        self.assertGreaterEqual(sub_y - fo_y, 1.45 * tsize + 0.35 * ssize)

        # Equation slide (index 3):
        # - .sf-fo-eq uses flex:0 0 auto;width:max-content; so wide formulas never flex-shrink off-center
        # - captioned equation renders actual caption text ("Gaussian King's Formula") + math, NOT "Equation 1: Equation 1"
        # - uncaptioned labeled equation renders "(2)" badge without a duplicate bottom caption
        eq_svg = data["slides"][3]["s"]
        ET.fromstring(eq_svg)
        self.assertIn("flex:0 0 auto;width:max-content;", eq_svg)
        self.assertIn("Gaussian King", eq_svg)
        self.assertNotIn("Equation 1: Equation 1", eq_svg)
        self.assertIn(">(2)<", eq_svg)
        self.assertNotIn("Equation 2", eq_svg)

        # Outer SVG CSS selectors must use direct-child "> svg" so KaTeX's internal <svg> (\sqrt) is never collapsed:
        for bad_selector in (".sf-frame svg {", ".sfp-svg-wrap svg {", ".sfp-next-thumb svg {", ".sf-lb-card svg {"):
            self.assertNotIn(bad_selector, html)
        self.assertIn(".sf-frame > svg", html)
        self.assertIn(".sf-lb-card > svg", html)
        self.assertIn(".katex svg { display: block; position: absolute; width: 100%; height: inherit;", html)

        # Visibility-aware fitBoxes is wired into go(index) and setGrid(open) for initially hidden slides:
        self.assertIn("fitBoxes: fitBoxes", html)
        self.assertIn("SF.fitBoxes(cards[cur]._frame)", html)

        # HtmlReport also uses direct-child ".sf-plot > svg, .sf-svg-stage > svg":
        rep_html = HtmlReport("Sqrt Report").addEquation(r"\sqrt{x^2 + y^2}").toHtml(compress=False)
        self.assertNotIn(".sf-plot svg {", rep_html)
        self.assertIn(".sf-plot > svg, .sf-svg-stage > svg", rep_html)

    def test_presentation_toc_slide_math_and_tooltip_only_katex(self):
        from svgflow import Flow

        # 1) Presentation TOC slide preserves KaTeX math in section titles without prematurely ellipsizing raw TeX:
        deck = Presentation("Math TOC Deck", theme="ocean", numbering="section")
        deck.addTocSlide("Outline")
        deck.addSection(r"Minimax Convergence ($\mathbb{E}[\|\hat{\theta}_n - \theta^*\|_2^2]$)")
        s = deck.addSlide(r"Rate ($\mathcal{O}(n^{-1})$)")
        s.addBullets(["Plain bullet"])
        html = deck.toHtml(compress=False)
        self.assertIn("KaTeX_AMS", html)
        data = _extract_payload(html)
        toc_svg = data["slides"][0]["s"]
        ET.fromstring(toc_svg)
        self.assertIn("<foreignObject", toc_svg)
        self.assertIn("theta", toc_svg)
        self.assertIn("pt", data["slides"][1])

        # 2) Tooltip-only Presentation still bundles KaTeX + required font family:
        deck_tip = Presentation("Tooltip Deck")
        f = Flow(180, 360)
        f.addNode("a", 180, 90, label=" Plain Node", tooltip=r"Gain $\mathcal{G}(s) = 1 / (s + 1)$")
        deck_tip.addSlide("Flow Tooltip", canvas=f)
        html_tip = deck_tip.toHtml(compress=False)
        self.assertIn('id="sf-katex-css"', html_tip)
        self.assertIn("KaTeX_Caligraphic", html_tip)

    def test_html_report_inline_markdown_code_bold_italic_and_math_protection(self):
        rep = HtmlReport(
            "Inside `svgflow.Flow`: **Routing** & *Layout*",
            description="Supports **bold**, *italic*, `inline_code`, and `$...$` literals",
            footer="Built with `svgflow` · **Zero CDN**",
            numbering="section",
            toc="auto",
        )
        rep.addReference("hanan1966", "Hanan (1966). *SIAM J. Appl. Math.* via `rectilinear` grid.")
        rep.addSection("1D & 2D Engines (`addDag`)", label="sec:eng")
        rep.addKpis([
            ("**2-Pass**", "`addElbowEdge`", "*Zero* collisions"),
        ])
        rep.addText([
            "1. **Incremental (`_batch_depth == 0`)**: runs *fast* $O(1)$ checks {cite:hanan1966} in {ref:sec:eng}.",
            "2. Literal math syntax `$S^* = \\mu + z\\sigma$` and literal `{cite:not_registered}` stay untouched inside code!",
            "3. Arithmetic `2 * 3 * 4` and 2 * 3 * 4 or x*y*z and snake_case_identifiers never misparse as emphasis.",
            "4. Combined ***bold italic*** and **outer *nested* bold** and ``code `with` backtick`` work cleanly.",
        ])
        rep.addTable(
            {
                "Method (`Flow`)": ["`_wrapNodeLabel`", "`_routeWithObstacles`"],
                "Complexity": ["**9-step** binary search ($W^*$)", "*Flat* Dijkstra ($2|X||Y|$)"],
            },
            caption="Summary of `Flow` internals (**Pass 1**).",
            label="tbl:md",
            lines="booktabs",
        )

        out = rep.toHtml(compress=False)
        payload = _extract_payload(out)

        # Page <title> strips markdown delimiters cleanly, while <h1> renders <code class="sf-code"> & <strong>/<em>:
        self.assertIn("<title>Inside svgflow.Flow: Routing &amp; Layout</title>", out)
        self.assertIn('<h1>Inside <code class="sf-code">svgflow.Flow</code>: <strong>Routing</strong> &amp; <em>Layout</em></h1>', out)
        self.assertIn('<code class="sf-code">$...$</code>', out)
        self.assertIn('<footer>Built with <code class="sf-code">svgflow</code>', out)

        blocks = payload["tabs"][0]["blocks"]
        sec_blk = blocks[0]
        self.assertEqual(sec_blk["title"], "1D & 2D Engines (addDag)")
        self.assertIn('<code class="sf-code">addDag</code>', sec_blk["title_html"])
        self.assertIn('<code class="sf-code">addDag</code>', sec_blk["toc_html"])

        kpi_html = blocks[1]["html"]
        self.assertIn("<strong>2-Pass</strong>", kpi_html)
        self.assertIn('<code class="sf-code">addElbowEdge</code>', kpi_html)
        self.assertIn("<em>Zero</em> collisions", kpi_html)

        prose_html = blocks[2]["html"]
        # Bold wrapping inline code AND math:
        self.assertIn('<strong>Incremental (<code class="sf-code">_batch_depth == 0</code>)</strong>', prose_html)
        self.assertIn("<em>fast</em>", prose_html)
        # Code span protects both $...$ math and {cite:not_registered}:
        self.assertIn('<code class="sf-code">$S^* = \\mu + z\\sigma$</code>', prose_html)
        self.assertIn('<code class="sf-code">{cite:not_registered}</code>', prose_html)
        # Arithmetic * and mid-word a*b*c stay literal:
        self.assertIn("2 * 3 * 4 or x*y*z and snake_case_identifiers", prose_html)
        # Nested / triple emphasis and double-backtick code spans:
        self.assertIn("<strong><em>bold italic</em></strong>", prose_html)
        self.assertIn("<strong>outer <em>nested</em> bold</strong>", prose_html)
        self.assertIn('<code class="sf-code">code `with` backtick</code>', prose_html)

        tbl_html = blocks[3]["s"]
        self.assertIn('<code class="sf-code">_wrapNodeLabel</code>', tbl_html)
        self.assertIn("<strong>9-step</strong>", tbl_html)
        self.assertIn("<strong>Pass 1</strong>", tbl_html)

        bib_html = blocks[-1]["html"]
        self.assertIn("<em>SIAM J. Appl. Math.</em>", bib_html)
        self.assertIn('<code class="sf-code">rectilinear</code>', bib_html)

        # Opting out via markdown=False preserves literal ** and backticks:
        raw_rep = HtmlReport("Plain", markdown=False).addText("Keep **stars** and `ticks` literal.")
        raw_html = raw_rep.toHtml(compress=False)
        raw_prose = _extract_payload(raw_html)["tabs"][0]["blocks"][0]["html"]
        self.assertIn("Keep **stars** and `ticks` literal.", raw_prose)
        self.assertNotIn("<strong>", raw_prose)
        self.assertNotIn("sf-code", raw_prose)


if __name__ == "__main__":
    unittest.main()
