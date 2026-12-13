import base64
import gzip
import json
import os
import re
import tempfile
import unittest

from svgflow import DataFramePlots, HtmlReport, Presentation
from svgflow.html_report import pack_text, svg_field

DATA_RE = re.compile(r'<script id="sf-data" type="application/json">(.*?)</script>', re.S)


def unpack(encoded: str) -> str:
    return gzip.decompress(base64.b64decode(encoded)).decode("utf-8")


def payload(html: str) -> dict:
    return json.loads(DATA_RE.search(html).group(1))


def table():
    rows = {"k": [], "x": [], "y": []}
    for k in ["a", "b", "c"]:
        for x in range(60):
            rows["k"].append(k)
            rows["x"].append(x)
            rows["y"].append((x * 7919 % 101) / 3.0)
    return rows


def report() -> HtmlReport:
    return HtmlReport("Z").addTab(DataFramePlots(table(), keys="k", x="x", y="y", name="T"))


def deck() -> Presentation:
    d = Presentation("Deck")
    d.addTitleSlide("Hello", "World")
    s = d.addSlide("Plot")
    s.subplot(0, 0, x_range=(0, 10), y_range=(0, 10)).addPlot(list(range(11)), [v % 4 for v in range(11)])
    return d


class PackTests(unittest.TestCase):
    def test_pack_roundtrip_and_reproducible(self):
        text = "<svg>\u00e9\u03c0 \u2211</svg>" * 50
        self.assertEqual(unpack(pack_text(text)), text)
        self.assertEqual(pack_text(text), pack_text(text))  # mtime=0 -> byte-identical output

    def test_svg_field_keeps_plain_markup_when_packing_does_not_help(self):
        self.assertEqual(svg_field("<svg/>", True), {"s": "<svg/>"})
        self.assertEqual(svg_field("<svg/>", False), {"s": "<svg/>"})
        big = "<svg>" + "<rect/>" * 200 + "</svg>"
        self.assertEqual(set(svg_field(big, True)), {"z"})


class ReportCompressionTests(unittest.TestCase):
    def test_default_is_compressed(self):
        panels = payload(report().toHtml())["tabs"][0]["panels"]
        self.assertTrue(all("z" in p and "s" not in p for p in panels))
        plain = payload(report().toHtml(compress=False))["tabs"][0]["panels"]
        self.assertTrue(all("s" in p and "z" not in p for p in plain))

    def test_compressed_panels_decode_to_plain_markup(self):
        plain_html = report().toHtml(compress=False)
        plain = payload(plain_html)["tabs"][0]["panels"]
        packed_html = report().toHtml(compress=True)
        packed = payload(packed_html)["tabs"][0]["panels"]
        self.assertEqual([p["k"] for p in packed], [p["k"] for p in plain])
        for p, q in zip(packed, plain):
            self.assertNotIn("s", p)
            self.assertEqual(unpack(p["z"]), q["s"])
        self.assertIn("DecompressionStream", packed_html)
        self.assertLess(len(packed_html), len(plain_html))

    def test_save_compresses_by_default_and_is_reproducible(self):
        with tempfile.TemporaryDirectory() as tmp:
            a, b, c = (os.path.join(tmp, n) for n in ("a.html", "b.html", "c.html"))
            report().save(a, compress=False)
            report().save(b)
            report().save(c)
            self.assertLess(os.path.getsize(b), os.path.getsize(a))
            with open(b, encoding="utf-8") as fb, open(c, encoding="utf-8") as fc:
                self.assertEqual(fb.read(), fc.read())


class DeckCompressionTests(unittest.TestCase):
    def test_compressed_slides_decode_to_plain_markup(self):
        plain = payload(deck().toHtml(compress=False))["slides"]
        packed = payload(deck().toHtml())["slides"]
        self.assertEqual(len(packed), len(plain))
        for p, q in zip(packed, plain):
            self.assertEqual((p["t"], p["w"], p["h"]), (q["t"], q["w"], q["h"]))
            self.assertEqual(unpack(p["z"]) if "z" in p else p["s"], q["s"])
        self.assertTrue(any("z" in p for p in packed))


if __name__ == "__main__":
    unittest.main()
