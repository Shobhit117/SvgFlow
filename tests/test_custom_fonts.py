import base64
import glob
import json
import os
import re
import struct
import tempfile
import unittest

from svgflow import (
    Canvas,
    DataFramePlots,
    Figure,
    Flow,
    FlowStyle,
    FontSpec,
    HtmlReport,
    Plot,
    PlotStyle,
    Presentation,
    Slide,
    SlideStyle,
    TableStyle,
    register_font,
    text_width,
)
from svgflow.text_metrics import _read_sfnt_tables, pack_sfnt_to_woff, resolve_font


def _system_ttf() -> str | None:
    for pattern in (
        r"C:\Windows\Fonts\arial.ttf",
        r"C:\Windows\Fonts\georgia.ttf",
        "/usr/share/fonts/**/DejaVuSans.ttf",
        "/Library/Fonts/*.ttf",
    ):
        hits = glob.glob(pattern, recursive=True)
        if hits:
            return hits[0]
    return None


def _system_bold_ttf() -> str | None:
    for pattern in (
        r"C:\Windows\Fonts\arialbd.ttf",
        r"C:\Windows\Fonts\georgiab.ttf",
        "/usr/share/fonts/**/DejaVuSans-Bold.ttf",
    ):
        hits = glob.glob(pattern, recursive=True)
        if hits:
            return hits[0]
    return None


def _inject_fvar_wght(ttf_bytes: bytes, min_w: int = 100, def_w: int = 400, max_w: int = 900) -> bytes:
    """Build a minimal valid SFNT copy with an added OpenType ``fvar`` ``wght`` axis table."""
    sfnt_ver = ttf_bytes[:4]
    num_tables = struct.unpack_from(">H", ttf_bytes, 4)[0]
    tables: list[tuple[bytes, bytes]] = []
    for i in range(num_tables):
        tag, _, off, ln = struct.unpack_from(">4sIII", ttf_bytes, 12 + i * 16)
        if tag != b"fvar":
            tables.append((tag, ttf_bytes[off : off + ln]))

    # Minimal 36-byte fvar table: 16-byte header + one 20-byte VariationAxisRecord ('wght')
    fvar_hdr = struct.pack(">HHHHHH", 1, 0, 16, 2, 1, 20) + struct.pack(">HH", 0, 0)
    axis_rec = struct.pack(
        ">4siiiHH",
        b"wght",
        min_w * 65536,
        def_w * 65536,
        max_w * 65536,
        0,
        256,
    )
    tables.append((b"fvar", fvar_hdr + axis_rec))
    tables.sort(key=lambda item: item[0])

    n = len(tables)
    cur_off = 12 + 16 * n
    dir_bytes = bytearray()
    body_bytes = bytearray()
    for tag, raw in tables:
        dir_bytes.extend(struct.pack(">4sIII", tag, 0, cur_off, len(raw)))
        padded = raw + b"\x00" * ((4 - len(raw) % 4) % 4)
        body_bytes.extend(padded)
        cur_off += len(padded)
    hdr = struct.pack(">4sHHHH", sfnt_ver, n, 0, 0, 0)
    return hdr + bytes(dir_bytes) + bytes(body_bytes)


def _wrap_sfnt_as_ttc(ttf_bytes: bytes) -> bytes:
    """Wrap a single SFNT font inside a minimal TTC v1.0 header pointing at offset 16."""
    ttc_hdr = struct.pack(">4sIII", b"ttcf", 0x00010000, 1, 16)
    shift = len(ttc_hdr)
    sfnt_ver = ttf_bytes[:4]
    num_tables = struct.unpack_from(">H", ttf_bytes, 4)[0]
    shifted = bytearray(ttf_bytes)
    for i in range(num_tables):
        pos = 12 + i * 16
        tag, csum, off, ln = struct.unpack_from(">4sIII", ttf_bytes, pos)
        struct.pack_into(">4sIII", shifted, pos, tag, csum, off + shift, ln)
    assert sfnt_ver in (b"\x00\x01\x00\x00", b"OTTO", b"true")
    return ttc_hdr + bytes(shifted)


@unittest.skipIf(_system_ttf() is None, "no system TTF available")
class CustomFontBundlingTests(unittest.TestCase):
    def test_woff_packing_shrinks_ttf_and_preserves_metrics(self):
        ttf_path = _system_ttf()
        assert ttf_path is not None
        with open(ttf_path, "rb") as f:
            raw_ttf = f.read()

        woff_bytes = pack_sfnt_to_woff(raw_ttf)
        self.assertIsNotNone(woff_bytes)
        assert woff_bytes is not None
        self.assertEqual(woff_bytes[:4], b"wOFF")
        self.assertLess(len(woff_bytes), len(raw_ttf))

        # Verify W3C WOFF 1.0 totalSfntSize invariant required by browser OTS sanitizers.
        _, _, total_len, num_tables, reserved, total_sfnt = struct.unpack_from(">4s4sIHHI", woff_bytes, 0)
        self.assertEqual(total_len, len(woff_bytes))
        self.assertEqual(reserved, 0)
        expected_sfnt = 12 + 16 * num_tables
        for i in range(num_tables):
            _, _, _, orig_len, _ = struct.unpack_from(">4sIIII", woff_bytes, 44 + i * 20)
            expected_sfnt += (orig_len + 3) & ~3
        self.assertEqual(total_sfnt, expected_sfnt)

        with tempfile.TemporaryDirectory() as d:
            woff_path = os.path.join(d, "packed.woff")
            with open(woff_path, "wb") as f:
                f.write(woff_bytes)
            self.assertEqual(set(_read_sfnt_tables(woff_path)), set(_read_sfnt_tables(ttf_path)))
            self.assertAlmostEqual(
                text_width("Quarterly Report 2026", 20, ttf_path),
                text_width("Quarterly Report 2026", 20, woff_path),
                places=6,
            )

    def test_ttc_extracts_to_woff_and_woff2_gives_helpful_error(self):
        ttf_path = _system_ttf()
        assert ttf_path is not None
        with open(ttf_path, "rb") as f:
            ttc_bytes = _wrap_sfnt_as_ttc(f.read())

        with tempfile.TemporaryDirectory() as d:
            ttc_path = os.path.join(d, "collection.ttc")
            with open(ttc_path, "wb") as f:
                f.write(ttc_bytes)
            c = Canvas(80, 240, font=ttc_path)
            c.addText("TTC text", 120, 40)
            svg = c.toSvg()
            self.assertIn("data:font/woff;base64,", svg)

            woff2_path = os.path.join(d, "unsupported.woff2")
            with open(woff2_path, "wb") as f:
                f.write(b"wOF2" + b"\x00" * 48)
            with self.assertRaisesRegex(ValueError, "WOFF2"):
                register_font("BadWoff2", woff2_path)

    def test_variable_font_emits_weight_range_in_font_face(self):
        ttf_path = _system_ttf()
        assert ttf_path is not None
        with open(ttf_path, "rb") as f:
            var_ttf = _inject_fvar_wght(f.read(), 100, 400, 900)

        with tempfile.TemporaryDirectory() as d:
            var_path = os.path.join(d, "VarSans.ttf")
            with open(var_path, "wb") as f:
                f.write(var_ttf)
            deck = Presentation("Variable Font Deck", font=var_path)
            deck.addTitleSlide(subtitle="Single variable TTF")
            html = deck.toHtml(compress=False)
            self.assertRegex(html, r"@font-face \{ font-family: '[^']+'; font-weight: 100 900; font-style: normal;")

    def test_resolve_font_supports_path_dict_and_fontspec_with_dedup(self):
        ttf_path = _system_ttf()
        assert ttf_path is not None
        bold_path = _system_bold_ttf() or ttf_path

        n1 = resolve_font(ttf_path)
        n2 = resolve_font(ttf_path)
        self.assertIsNotNone(n1)
        self.assertEqual(n1, n2)

        spec = register_font("SpecFont", ttf_path, bold=bold_path)
        self.assertIsInstance(spec, FontSpec)
        self.assertEqual(resolve_font(spec), "SpecFont")

        dict_name = resolve_font({"regular": ttf_path, "bold": bold_path})
        self.assertEqual(dict_name, resolve_font({"regular": ttf_path, "bold": bold_path}))

        with self.assertRaises(ValueError):
            resolve_font({"bold": bold_path})
        with self.assertRaises(ValueError):
            resolve_font({"regular": ttf_path, "unknown_key": "x"})

    def test_canvas_plot_figure_flow_and_table_accept_font(self):
        ttf_path = _system_ttf()
        assert ttf_path is not None
        spec = register_font(" CustomDeckFont ", ttf_path)
        self.assertEqual(spec.name, "CustomDeckFont")

        fig = Figure(320, 640, rows=1, cols=2, title="Figure Header", font=ttf_path)
        ax = fig.subplot(0, 0, x_range=(0, 10), y_range=(0, 100))
        ax.easyAxes()
        ax.addPlot([0, 10], [10, 90], label="Series")
        ax.addAxisLabels("X", "Y")
        ax.addLegend()

        fl = fig.subflow(0, 1, style=FlowStyle(font="CustomDeckFont"))
        fl.addRow(["Ingest", "Model", "Deploy"])

        svg = fig.toSvg()
        self.assertIn("font-family=\"'CustomDeckFont'\"", svg)
        self.assertEqual(svg.count("data:font/woff;base64,"), 2)

        c_tbl = Canvas(200, 400)
        c_tbl.addTable({"Col": ["A", "B"], "Val": [1, 2]}, 200, 100, style=TableStyle(font="CustomDeckFont"))
        tbl_svg = c_tbl.toSvg()
        self.assertIn("font-family=\"'CustomDeckFont'\"", tbl_svg)
        self.assertIn("@font-face { font-family: 'CustomDeckFont'", tbl_svg)

        p = Plot(240, 400, style=PlotStyle(font="CustomDeckFont"))
        self.assertEqual(p.default_font, "CustomDeckFont")
        f_direct = Flow(180, 360, font="CustomDeckFont")
        self.assertEqual(f_direct.default_font, "CustomDeckFont")

    def test_html_report_bundles_custom_font_once_for_page_tables_and_plots(self):
        ttf_path = _system_ttf()
        assert ttf_path is not None
        bold_path = _system_bold_ttf() or ttf_path

        df = {
            "region": ["North", "North", "South", "South"],
            "month": [1, 2, 1, 2],
            "revenue": [10.0, 14.5, 8.0, 12.0],
        }
        plots = DataFramePlots(df, keys="region", x="month", y="revenue")

        report = HtmlReport(
            "Self-Contained Font Report",
            description="No external font links.",
            font={"name": "ReportBrand", "regular": ttf_path, "bold": bold_path},
        )
        report.addTab(plots, name="Explorer")
        report.addTab(name="Narrative")
        report.addSection("Summary")
        report.addText("Custom font applies to prose, headings, controls and plots.")
        report.addTable({"Metric": ["MAE", "RMSE"], "Score": [1.2, 1.8]}, caption="Error summary.")
        report.addTable({"Code": ["SKU-1"], "Qty": [42]}, font="mono")

        html = report.toHtml(compress=False)
        # Page-level CSS variable points to the embedded font:
        self.assertIn(":root { --sf-font: 'ReportBrand'", html)
        # Embedded only ONCE inside <style id="sf-fonts"> (2 faces: regular + bold), not per plot panel:
        fonts_style = re.search(r'<style id="sf-fonts">(.*?)</style>', html, re.S)
        self.assertIsNotNone(fonts_style)
        assert fonts_style is not None
        self.assertEqual(fonts_style.group(1).count("@font-face"), 2)
        self.assertEqual(html.count("@font-face"), 2)
        # DataFramePlots inherited ReportBrand automatically (inside JSON payload SVGs):
        data_match = re.search(r'<script id="sf-data" type="application/json">(.*?)</script>', html, re.S)
        self.assertIsNotNone(data_match)
        assert data_match is not None
        payload = json.loads(data_match.group(1))
        explorer_svg = payload["tabs"][0]["panels"][0]["s"]
        self.assertIn("font-family=\"'ReportBrand'\"", explorer_svg)
        # Per-table font override on second HTML table:
        narrative_tbl_html = payload["tabs"][1]["blocks"][3]["s"]
        self.assertIn("--sf-tfont:", narrative_tbl_html)
        # Strictly self-contained (zero external http/https stylesheet or font links):
        self.assertNotIn("<link ", html)
        self.assertNotIn("url(http", html)
        self.assertNotIn("https://", html)

        # Verify embedded WOFF base64 decodes cleanly to valid WOFF magic bytes:
        b64_match = re.search(r"data:font/woff;base64,([A-Za-z0-9+/=]+)", fonts_style.group(1))
        self.assertIsNotNone(b64_match)
        assert b64_match is not None
        self.assertEqual(base64.b64decode(b64_match.group(1))[:4], b"wOFF")

    def test_presentation_bundles_custom_font_across_slides_and_themes(self):
        ttf_path = _system_ttf()
        assert ttf_path is not None

        deck = Presentation(
            "Custom Font Talk",
            subtitle="Bundled in one HTML file",
            theme="ocean",
            font=ttf_path,
        )
        font_name = deck.font
        self.assertIsNotNone(font_name)
        assert font_name is not None

        deck.addTitleSlide(meta="December 2026")
        deck.addTocSlide("Outline")
        deck.addSection("Results", divider=True)

        s1 = deck.addSlide("Light Theme Slide", rows=1, cols=2)
        s1.addBullets(["Bullet one", ("Nested", ["Detail A"])], row=0, col=0, title="Highlights", card=True)
        s1.addTable({"Hub": ["East", "West"], "Fill": [0.98, 0.96]}, row=0, col=1, caption="Service level")

        # Per-slide theme override should still inherit the presentation's bundled font:
        s2 = deck.addSlide("Dark Theme Slide", theme="midnight")
        s2.addTextBox("Callout metric\n\n99.4% uptime", title="Reliability", card=True, align="center")
        self.assertEqual(s2.default_font, font_name)

        html = deck.toHtml(compress=False)
        self.assertIn(f":root {{ --sf-font: '{font_name}'", html)
        fonts_style = re.search(r'<style id="sf-fonts">(.*?)</style>', html, re.S)
        self.assertIsNotNone(fonts_style)
        assert fonts_style is not None
        # Single regular TTF embedded exactly once across all 5 slides:
        self.assertEqual(fonts_style.group(1).count("@font-face"), 1)
        self.assertEqual(html.count("@font-face"), 1)
        data_match = re.search(r'<script id="sf-data" type="application/json">(.*?)</script>', html, re.S)
        self.assertIsNotNone(data_match)
        assert data_match is not None
        deck_data = json.loads(data_match.group(1))
        for slide_entry in deck_data["slides"]:
            self.assertIn(f"font-family=\"'{font_name}'\"", slide_entry["s"])
        self.assertNotIn("<link ", html)
        self.assertNotIn("url(http", html)
        self.assertNotIn("https://", html)

        # SlideStyle.theme(..., font=...) and registerFont(..., make_default=True) also work:
        styled = SlideStyle.theme("nord", font=ttf_path)
        self.assertEqual(styled.font, font_name)
        deck2 = Presentation("Registered Font Talk")
        deck2.registerFont("TalkFont", ttf_path, make_default=True)
        self.assertEqual(deck2.font, "TalkFont")
        s_reg = deck2.addSlide("Slide 1")
        self.assertEqual(s_reg.default_font, "TalkFont")


if __name__ == "__main__":
    unittest.main()
