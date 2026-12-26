"""Minimal pure-Python stdlib PNG decoder for AWS Terrarium DEM tiles.

Avoids adding Pillow/numpy dependencies while accurately decoding 8-bit non-interlaced
RGB, RGBA, and Grayscale PNG images across all five PNG scanline filters (0-4).
"""

from __future__ import annotations

import struct
import zlib

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


class PNGDecodeError(ValueError):
    """Raised when a PNG buffer is malformed or uses an unsupported format."""


def _paeth(a: int, b: int, c: int) -> int:
    p = a + b - c
    pa = abs(p - a)
    pb = abs(p - b)
    pc = abs(p - c)
    if pa <= pb and pa <= pc:
        return a
    if pb <= pc:
        return b
    return c


def decode_png_rgb(data: bytes) -> tuple[int, int, int, bytearray]:
    """Return (width, height, channels, raw_pixels_row_major) for 8-bit PNG."""
    if len(data) < 8 or data[:8] != PNG_SIGNATURE:
        raise PNGDecodeError("Invalid PNG signature.")

    pos = 8
    width = height = bit_depth = color_type = interlace = 0
    idat_parts: list[bytes] = []

    while pos + 8 <= len(data):
        length, chunk_type = struct.unpack(">I4s", data[pos : pos + 8])
        pos += 8
        if pos + length + 4 > len(data):
            raise PNGDecodeError("Truncated PNG chunk.")
        chunk = data[pos : pos + length]
        pos += length + 4  # skip CRC

        if chunk_type == b"IHDR":
            width, height, bit_depth, color_type, _comp, _filt, interlace = struct.unpack(
                ">IIBBBBB", chunk
            )
            if bit_depth != 8:
                raise PNGDecodeError(f"Unsupported PNG bit depth: {bit_depth}")
            if interlace != 0:
                raise PNGDecodeError("Interlaced PNG tiles are not supported.")
        elif chunk_type == b"IDAT":
            idat_parts.append(chunk)
        elif chunk_type == b"IEND":
            break

    if width <= 0 or height <= 0 or not idat_parts:
        raise PNGDecodeError("Incomplete PNG image metadata.")

    channels_map = {0: 1, 2: 3, 4: 2, 6: 4}
    channels = channels_map.get(color_type)
    if channels is None:
        raise PNGDecodeError(f"Unsupported PNG color type: {color_type}")

    stride = width * channels
    raw = zlib.decompress(b"".join(idat_parts))
    expected_len = height * (stride + 1)
    if len(raw) < expected_len:
        raise PNGDecodeError("Decompressed PNG scanline buffer too short.")

    out = bytearray(height * stride)
    src_pos = 0
    prev_row = bytearray(stride)

    for y in range(height):
        flt = raw[src_pos]
        src_pos += 1
        row_start = y * stride
        for i in range(stride):
            x = raw[src_pos + i]
            a = out[row_start + i - channels] if i >= channels else 0
            b = prev_row[i]
            c = prev_row[i - channels] if i >= channels else 0
            if flt == 0:
                val = x
            elif flt == 1:
                val = (x + a) & 0xFF
            elif flt == 2:
                val = (x + b) & 0xFF
            elif flt == 3:
                val = (x + ((a + b) >> 1)) & 0xFF
            elif flt == 4:
                val = (x + _paeth(a, b, c)) & 0xFF
            else:
                raise PNGDecodeError(f"Unsupported PNG filter type: {flt}")
            out[row_start + i] = val
        prev_row[:] = out[row_start : row_start + stride]
        src_pos += stride

    return width, height, channels, out


def terrarium_rgb_to_metres(r: int, g: int, b: int) -> float | None:
    """Convert Mapzen/AWS Terrarium RGB pixel to elevation in metres.

    Formula: (R * 256 + G + B / 256) - 32768
    Rejects out-of-range NoData values (< -500 m or > 9000 m).
    """
    h = (r * 256.0 + g + b / 256.0) - 32768.0
    if -500.0 <= h <= 9000.0:
        return h
    return None
