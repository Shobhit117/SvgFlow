"""Raster image helpers: encode images as self-contained base64 ``data:`` URIs.

Everything here uses the standard library (plus NumPy, already a dependency)
so that images can be embedded directly inside SVG markup. The resulting SVG,
HTML report or presentation therefore stays a single shareable file with no
external image references.
"""

from __future__ import annotations

import base64
import binascii
import os
import re
import struct
import zlib
from typing import Any

import numpy as np

__all__ = ["image_data_uri", "image_pixel_size", "encode_png"]

_EXT_MIME = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".jfif": "image/jpeg",
    ".gif": "image/gif",
    ".webp": "image/webp",
    ".bmp": "image/bmp",
    ".svg": "image/svg+xml",
}

_DATA_URI_RE = re.compile(r"^data:([\w.+/-]+)?((?:;[\w=.+-]+)*?)(;base64)?,(.*)$", re.S)


def _sniff_mime(data: bytes) -> str | None:
    """Guess an image MIME type from the leading magic bytes."""
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8"):
        return "image/jpeg"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    if data[:2] == b"BM":
        return "image/bmp"
    head = data[:512].lstrip().lower()
    if head.startswith(b"<svg") or (head.startswith(b"<?xml") and b"<svg" in head):
        return "image/svg+xml"
    return None


def image_pixel_size(data: bytes) -> tuple[int, int] | None:
    """Return the intrinsic ``(width, height)`` in pixels of PNG/JPEG/GIF/WebP/BMP bytes.

    Only the file header is parsed (no decoding). Returns ``None`` when the
    format is unknown or the header is malformed.
    """
    try:
        if data.startswith(b"\x89PNG\r\n\x1a\n") and data[12:16] == b"IHDR":
            w, h = struct.unpack(">II", data[16:24])
            return int(w), int(h)
        if data[:6] in (b"GIF87a", b"GIF89a"):
            w, h = struct.unpack("<HH", data[6:10])
            return int(w), int(h)
        if data[:2] == b"BM":
            w, h = struct.unpack("<ii", data[18:26])
            return abs(int(w)), abs(int(h))
        if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
            chunk = data[12:16]
            if chunk == b"VP8X":
                w = 1 + int.from_bytes(data[24:27], "little")
                h = 1 + int.from_bytes(data[27:30], "little")
                return w, h
            if chunk == b"VP8 ":
                w, h = struct.unpack("<HH", data[26:30])
                return w & 0x3FFF, h & 0x3FFF
            if chunk == b"VP8L":
                b = data[21:25]
                w = 1 + (((b[1] & 0x3F) << 8) | b[0])
                h = 1 + (((b[3] & 0x0F) << 10) | (b[2] << 2) | ((b[1] & 0xC0) >> 6))
                return w, h
            return None
        if data.startswith(b"\xff\xd8"):
            i = 2
            n = len(data)
            while i + 9 < n:
                if data[i] != 0xFF:
                    i += 1
                    continue
                marker = data[i + 1]
                if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7 or marker == 0xFF:
                    i += 1 if marker == 0xFF else 2
                    continue
                seg_len = struct.unpack(">H", data[i + 2:i + 4])[0]
                if marker in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
                    h, w = struct.unpack(">HH", data[i + 5:i + 9])
                    return int(w), int(h)
                i += 2 + seg_len
            return None
    except (struct.error, IndexError):
        return None
    return None


def encode_png(array: Any) -> bytes:
    """Encode a NumPy array as PNG bytes using only ``zlib``.

    Accepts ``(H, W)`` grayscale, ``(H, W, 3)`` RGB or ``(H, W, 4)`` RGBA
    arrays. Integer arrays are clipped to 0..255; float arrays are treated as
    0..1 intensities. ``NaN`` values become transparent black for floats.
    """
    arr = np.asarray(array)
    if arr.ndim == 3 and arr.shape[2] == 1:
        arr = arr[:, :, 0]
    if arr.ndim not in (2, 3) or (arr.ndim == 3 and arr.shape[2] not in (3, 4)):
        raise ValueError("image arrays must have shape (H, W), (H, W, 3) or (H, W, 4)")
    if arr.shape[0] == 0 or arr.shape[1] == 0:
        raise ValueError("image arrays must not be empty")
    if np.issubdtype(arr.dtype, np.floating):
        nan = np.isnan(arr)
        if nan.any():
            if arr.ndim == 2:
                arr = np.stack([arr, arr, arr, np.where(nan, 0.0, 1.0)], axis=-1)
            elif arr.shape[2] == 3:
                arr = np.concatenate([arr, np.where(nan.any(axis=2, keepdims=True), 0.0, 1.0)], axis=-1)
            arr = np.nan_to_num(arr, nan=0.0)
        arr = np.round(np.clip(arr, 0.0, 1.0) * 255)
    elif arr.dtype == np.bool_:
        arr = arr.astype(np.uint8) * 255
    arr = np.clip(arr, 0, 255).astype(np.uint8)
    h, w = arr.shape[:2]
    color_type = 0 if arr.ndim == 2 else (2 if arr.shape[2] == 3 else 6)
    rows = arr.reshape(h, -1)
    raw = b"".join(b"\x00" + rows[r].tobytes() for r in range(h))

    def chunk(tag: bytes, payload: bytes) -> bytes:
        """Build one length-prefixed, CRC-terminated PNG chunk."""
        return struct.pack(">I", len(payload)) + tag + payload + struct.pack(">I", zlib.crc32(tag + payload) & 0xFFFFFFFF)

    ihdr = struct.pack(">IIBBBBB", w, h, 8, color_type, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b"")


def _source_bytes(source: Any, mime: str | None) -> tuple[bytes, str | None]:
    """Resolve an image source to raw bytes and an (optional) explicit MIME type."""
    if isinstance(source, (bytes, bytearray, memoryview)):
        return bytes(source), mime
    if isinstance(source, np.ndarray):
        return encode_png(source), "image/png"
    if hasattr(source, "save") and hasattr(source, "size") and hasattr(source, "mode"):
        import io

        buf = io.BytesIO()
        source.save(buf, format="PNG")
        return buf.getvalue(), "image/png"
    if isinstance(source, (str, os.PathLike)):
        path = os.fspath(source)
        with open(path, "rb") as f:
            data = f.read()
        if mime is None:
            mime = _EXT_MIME.get(os.path.splitext(path)[1].lower())
        return data, mime
    raise TypeError(
        "image source must be a file path, bytes, a data: URI, a NumPy array or a PIL image; "
        f"got {type(source).__name__}"
    )


def image_data_uri(source: Any, mime: str | None = None) -> tuple[str, tuple[int, int] | None]:
    """Return ``(data_uri, pixel_size)`` for an image source.

    ``source`` may be a file path, raw image ``bytes``, an existing ``data:``
    URI string, a NumPy array (encoded as PNG) or a PIL image. ``mime``
    overrides the detected MIME type. ``pixel_size`` is the intrinsic
    ``(width, height)`` or ``None`` when it cannot be determined (e.g. SVG).
    Remote URLs are rejected so outputs never depend on external resources.
    """
    if isinstance(source, str) and source.startswith("data:"):
        m = _DATA_URI_RE.match(source)
        if not m:
            raise ValueError("malformed data: URI")
        payload = m.group(4)
        size = None
        if m.group(3):
            try:
                head = re.sub(r"\s+", "", payload[:70000])[:65536]
                head = head[:len(head) - len(head) % 4]
                size = image_pixel_size(base64.b64decode(head))
            except (binascii.Error, ValueError):
                size = None
        return source, size
    if isinstance(source, str) and re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*://", source):
        raise ValueError("remote image URLs are not supported; pass a local file, bytes or array so the image can be embedded")
    data, mime = _source_bytes(source, mime)
    sniffed = _sniff_mime(data)
    mime = mime or sniffed
    if mime is None:
        raise ValueError("could not detect the image format; pass mime='image/png' (or similar)")
    size = image_pixel_size(data)
    return f"data:{mime};base64,{base64.b64encode(data).decode('ascii')}", size
