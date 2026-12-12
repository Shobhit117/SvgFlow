import glob
import os
import struct
import sys
import tempfile
import unittest
import zlib

from svgflow.text_metrics import register_font, text_width


def _system_ttf():
    for pattern in (r"C:\Windows\Fonts\arial.ttf", "/usr/share/fonts/**/DejaVuSans.ttf", "/Library/Fonts/*.ttf"):
        hits = glob.glob(pattern, recursive=True)
        if hits:
            return hits[0]
    return None


def _ttf_to_woff(ttf_bytes: bytes) -> bytes:
    """Wrap raw uncompressed TrueType SFNT bytes into a valid WOFF 1.0 container for testing."""
    sfnt_ver = ttf_bytes[:4]
    num_tables = struct.unpack_from(">H", ttf_bytes, 4)[0]
    entries = []
    for i in range(num_tables):
        tag, checksum, off, ln = struct.unpack_from(">4sIII", ttf_bytes, 12 + i * 16)
        raw_tbl = ttf_bytes[off : off + ln]
        comp = zlib.compress(raw_tbl)
        payload = comp if len(comp) < len(raw_tbl) else raw_tbl
        entries.append((tag, payload, len(raw_tbl), checksum))

    header_len = 44 + 20 * num_tables
    cur_off = header_len
    dir_bytes = bytearray()
    body_bytes = bytearray()
    for tag, payload, orig_len, checksum in entries:
        dir_bytes.extend(struct.pack(">4sIIII", tag, cur_off, len(payload), orig_len, checksum))
        padded = payload + (b"\x00" * ((4 - len(payload) % 4) % 4))
        body_bytes.extend(padded)
        cur_off += len(padded)

    total_len = header_len + len(body_bytes)
    header = struct.pack(">4s4sIHHIHH5I", b"wOFF", sfnt_ver, total_len, num_tables, 0, len(ttf_bytes), 1, 0, 0, 0, 0, 0, 0)
    return header + bytes(dir_bytes) + bytes(body_bytes)


class TextWidthTests(unittest.TestCase):
    def test_width_uses_glyph_metrics(self):
        self.assertGreater(text_width("WWWW", 16), text_width("iiii", 16))

    def test_width_scales_with_font_size(self):
        self.assertAlmostEqual(text_width("legend", 20), 2 * text_width("legend", 10))

    def test_negative_size_is_rejected(self):
        with self.assertRaises(ValueError):
            text_width("legend", -1)

    def test_base14_aliases_and_unicode_punctuation(self):
        self.assertAlmostEqual(text_width("Hello · World — 2026", 16, "helv"), text_width("Hello · World — 2026", 16, "Helvetica"))
        self.assertAlmostEqual(text_width("abcd", 10, "cour"), 24.0)
        with self.assertRaises(ValueError):
            text_width("abc", 12, "not_a_builtin_face")

    def test_pymupdf_is_not_imported(self):
        self.assertIsNone(sys.modules.get("pymupdf"))
        self.assertIsNone(sys.modules.get("fitz"))

    @unittest.skipIf(_system_ttf() is None, "no system TTF available")
    def test_woff_and_ttf_measure_identically_and_bad_files_fail(self):
        ttf_path = _system_ttf()
        register_font("MetricTtf", ttf_path)
        with open(ttf_path, "rb") as f:
            woff_bytes = _ttf_to_woff(f.read())
        with tempfile.TemporaryDirectory() as d:
            woff_path = os.path.join(d, "test.woff")
            with open(woff_path, "wb") as f:
                f.write(woff_bytes)
            register_font("MetricWoff", woff_path)
            self.assertAlmostEqual(
                text_width("SvgFlow 123.45", 18, "MetricTtf"),
                text_width("SvgFlow 123.45", 18, "MetricWoff"),
                places=6,
            )

            bad_path = os.path.join(d, "bad.ttf")
            with open(bad_path, "wb") as f:
                f.write(b"not a font file at all")
            with self.assertRaises(ValueError):
                register_font("BadFont", bad_path)
            with self.assertRaises(FileNotFoundError):
                register_font("MissingFont", os.path.join(d, "missing.ttf"))


if __name__ == "__main__":
    unittest.main()
