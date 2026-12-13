"""Tests for embedding raster images as base64 data URIs."""

from __future__ import annotations

import base64
import os
import re
import shutil
import struct
import tempfile
import unittest
import zlib

import numpy as np

from svgflow import Canvas, DataFramePlots, Figure, HtmlReport, Presentation
from svgflow.images import encode_png, image_data_uri, image_pixel_size


def tiny_jpeg_header(width: int, height: int) -> bytes:
    """Return a minimal JPEG-like byte string with an SOF0 frame for size parsing."""
    app0 = b"\xff\xe0" + struct.pack(">H", 16) + b"JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00"
    sof0 = b"\xff\xc0" + struct.pack(">HBHHB", 11, 8, height, width, 1) + b"\x01\x11\x00"
    return b"\xff\xd8" + app0 + sof0 + b"\xff\xd9"


def checker(h: int = 6, w: int = 9) -> np.ndarray:
    """Return a small RGB checkerboard array."""
    yy, xx = np.mgrid[0:h, 0:w]
    on = ((yy + xx) % 2).astype(float)
    return np.stack([on, 0.4 * np.ones_like(on), 1 - on], axis=-1)


class ImageEncodingTests(unittest.TestCase):
    """Encoding and header parsing."""

    def test_encode_png_roundtrip_header(self) -> None:
        """Arrays become valid PNGs whose IHDR reports the array shape."""
        png = encode_png(checker())
        self.assertTrue(png.startswith(b"\x89PNG\r\n\x1a\n"))
        self.assertEqual(image_pixel_size(png), (9, 6))
        # IDAT decompresses to H rows of (1 filter byte + W*3 bytes)
        idat_len = struct.unpack(">I", png[33:37])[0]
        raw = zlib.decompress(png[41:41 + idat_len])
        self.assertEqual(len(raw), 6 * (1 + 9 * 3))

    def test_grayscale_rgba_and_nan(self) -> None:
        """Grayscale, RGBA and NaN-containing float arrays are encoded."""
        self.assertEqual(encode_png(np.zeros((3, 4), dtype=np.uint8))[25], 0)
        self.assertEqual(encode_png(np.zeros((3, 4, 4)))[25], 6)
        nan = np.array([[0.0, np.nan], [1.0, 0.5]])
        self.assertEqual(encode_png(nan)[25], 6)
        with self.assertRaises(ValueError):
            encode_png(np.zeros((2, 2, 5)))

    def test_jpeg_size_and_mime(self) -> None:
        """JPEG bytes are sniffed and their SOF size parsed."""
        uri, size = image_data_uri(tiny_jpeg_header(640, 480))
        self.assertTrue(uri.startswith("data:image/jpeg;base64,"))
        self.assertEqual(size, (640, 480))

    def test_data_uri_passthrough_and_url_rejected(self) -> None:
        """Existing data URIs are kept and remote URLs refused."""
        uri0, _ = image_data_uri(checker())
        uri, size = image_data_uri(uri0)
        self.assertEqual(uri, uri0)
        self.assertEqual(size, (9, 6))
        with self.assertRaises(ValueError):
            image_data_uri("https://example.com/cat.png")
        with self.assertRaises(ValueError):
            image_data_uri(b"not an image")

    def test_file_path_source(self) -> None:
        """Image files are read and embedded with an extension-derived MIME."""
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "pic.png")
            with open(p, "wb") as f:
                f.write(encode_png(checker()))
            uri, size = image_data_uri(p)
        self.assertTrue(uri.startswith("data:image/png;base64,"))
        self.assertEqual(size, (9, 6))


class CanvasImageTests(unittest.TestCase):
    """Canvas.addImage placement and sizing."""

    def test_auto_size_and_aspect(self) -> None:
        """Missing dimensions follow the intrinsic size/aspect ratio."""
        c = Canvas(400, 300)
        self.assertEqual(c.addImage(checker(), 0, 0), (9.0, 6.0))
        self.assertEqual(c.addImage(checker(), 0, 0, width=90), (90.0, 60.0))
        self.assertEqual(c.addImage(checker(), 0, 0, height=30), (45.0, 30.0))
        svg = c.toSvg()
        self.assertEqual(svg.count("<image "), 3)
        self.assertIn('xlink:href="data:image/png;base64,', svg)
        self.assertNotRegex(svg, r'href="(?!data:|#)')

    def test_anchor_fit_and_options(self) -> None:
        """Anchors shift the box; fit maps to preserveAspectRatio."""
        c = Canvas(400, 300)
        c.addImage(checker(), 200, 150, 100, 50, anchor="middle", baseline="middle", fit="cover", smooth=False, opacity=0.5)
        svg = c.toSvg()
        self.assertIn('translate(150.00 125.00)', svg)
        self.assertIn('preserveAspectRatio="xMidYMid slice"', svg)
        self.assertIn('image-rendering:pixelated', svg)
        self.assertIn('opacity="0.5"', svg)
        with self.assertRaises(ValueError):
            c.addImage(checker(), 0, 0, 10, 10, fit="zoom")  # type: ignore[arg-type]

    def test_svg_source_requires_size(self) -> None:
        """SVG sources have no pixel header, so a size is required."""
        svg_bytes = b'<svg xmlns="http://www.w3.org/2000/svg" width="10" height="10"/>'
        c = Canvas(100, 100)
        with self.assertRaises(ValueError):
            c.addImage(svg_bytes, 0, 0)
        c.addImage(svg_bytes, 0, 0, 20, 20)
        self.assertIn("data:image/svg+xml;base64,", c.toSvg())

    def test_figure_and_report_embed(self) -> None:
        """Images survive Figure composition and single-file HTML reports."""
        fig = Figure(300, 600, 1, 2)
        cv = fig.subcanvas(0, 0)
        cv.addImage(checker(), 10, 10, 100)
        fig.subplot(0, 1).addPlot([0, 1], [0, 1])
        self.assertIn("data:image/png;base64,", fig.toSvg())

        def render(key, rows):
            """Return a canvas holding one embedded image per group."""
            c = Canvas(120, 160)
            c.addImage(checker(), 0, 0, 160)
            return c

        table = {"k": ["a", "b"], "v": [1, 2]}
        html = HtmlReport("imgs").addTab(DataFramePlots(table, keys="k", render=render)).toHtml(compress=False)
        self.assertIn("data:image/png;base64,", html)
        self.assertNotRegex(html, r"<(script|link|img)[^>]+(src|href)=")
        self.assertNotRegex(html, r'href="https?:')


class SlideImageTests(unittest.TestCase):
    """Slide.addImageBox layout and presentation export."""

    def _deck(self) -> Presentation:
        """Build a small deck with an image slide."""
        deck = Presentation("imgs")
        slide = deck.addSlide("Picture", rows=1, cols=2)
        self.box = slide.addImageBox(checker(60, 90), 0, 0, caption="A checkerboard", card=True, title="Image")
        slide.addImageBox(checker(), 0, 1, fit="cover")
        return deck

    def test_contain_keeps_aspect_inside_cell(self) -> None:
        """Contain-fit boxes keep the image aspect ratio."""
        deck = self._deck()
        x, y, w, h = self.box
        self.assertAlmostEqual(w / h, 1.5, places=3)
        html = deck.toHtml()
        self.assertNotRegex(html, r"<(script|link|img)[^>]+(src|href)=")

    @unittest.skipUnless(shutil.which("inkscape"), "inkscape not installed")
    def test_inkscape_pdf_export_with_images(self) -> None:
        """Inkscape embeds base64 raster images in exported PDFs."""
        deck = self._deck()
        c = Canvas(200, 200)
        c.addImage(checker(), 0, 0, 200)
        with tempfile.TemporaryDirectory() as d:
            pdf = os.path.join(d, "c.pdf")
            c.export(pdf, "pdf")
            with open(pdf, "rb") as f:
                data = f.read()
            self.assertTrue(data.startswith(b"%PDF"))
            self.assertRegex(data, rb"/Subtype\s*/Image")
            deck_pdf = os.path.join(d, "deck.pdf")
            deck.export(deck_pdf, "pdf")
            with open(deck_pdf, "rb") as f:
                self.assertRegex(f.read(), rb"/Subtype\s*/Image")


if __name__ == "__main__":
    unittest.main()
