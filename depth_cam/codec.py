"""Jazzy compressedDepth PNG, ConfigHeader followed by a quantized inverse-depth PNG."""

import struct
from binascii import crc32
from time import monotonic

import cv2
import numpy as np


try:
    from . import _png
except ImportError:
    _png = None


def png_chunk(kind, data):
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", crc32(data, crc32(kind)))


def compress_depth(z, max_m, quantization, png_level, times=None):
    a = np.float32(quantization * (quantization + 1))
    b = np.float32(1 - a / max_m)
    header = struct.pack("=iff", 0, a, b)
    if png_level == 1 and _png is not None:
        h, w = z.shape
        scanlines = _png.scanlines(np.require(z, dtype=np.float32, requirements=["C", "A"]), max_m, a, b)
        if times is not None:
            times["encode"] = monotonic()
        ihdr = struct.pack(">IIBBBBB", w, h, 16, 0, 0, 0, 0)
        return b"".join(
            (
                header,
                bytes.fromhex("89504e470d0a1a0a"),
                png_chunk(b"IHDR", ihdr),
                png_chunk(b"IDAT", _png.deflate(scanlines)),
                png_chunk(b"IEND", b""),
            )
        )
    valid = (z > 0) & (z < max_m)
    disparity = np.zeros_like(z)
    with np.errstate(over="ignore"):
        np.divide(a, z, out=disparity, where=valid)
        disparity[valid] += b
    # Zero is invalid. Very close points can exceed the uint16 code space.
    disparity[(disparity >= 65536) | (disparity < 1)] = 0
    codes = disparity.astype(np.uint16)
    if times is not None:
        times["encode"] = monotonic()
    ok, encoded = cv2.imencode(".png", codes, [cv2.IMWRITE_PNG_COMPRESSION, png_level])
    if not ok:
        raise RuntimeError("depth PNG encoding failed")
    return header + encoded.tobytes()
