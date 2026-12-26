"""Pure-Python Mapbox Vector Tile (MVT v2.1) PBF decoder.

Zero external dependencies (uses Python stdlib only) for reliable decoding on
Windows/Python 3.14. Extracts polygon, linestring, and point features along
with decoded property dictionaries and converts tile-local coordinates to
WGS84 (EPSG:4326) longitude/latitude.
"""

from __future__ import annotations

import gzip
import math
from dataclasses import dataclass
from typing import Any


@dataclass
class MVTFeature:
    layer: str
    feature_id: int
    geom_type: str  # "Point" | "LineString" | "Polygon"
    properties: dict[str, Any]
    rings: list[list[tuple[float, float]]]  # WGS84 [lon, lat] rings/lines


def _read_varint(buf: bytes, pos: int) -> tuple[int, int]:
    result = 0
    shift = 0
    n = len(buf)
    while pos < n:
        b = buf[pos]
        pos += 1
        result |= (b & 0x7F) << shift
        if not (b & 0x80):
            return result, pos
        shift += 7
    raise ValueError("Truncated varint in MVT payload")


def _zigzag(n: int) -> int:
    return (n >> 1) ^ -(n & 1)


def _skip_field(buf: bytes, pos: int, wire_type: int) -> int:
    if wire_type == 0:
        _, pos = _read_varint(buf, pos)
        return pos
    if wire_type == 1:
        return pos + 8
    if wire_type == 2:
        length, pos = _read_varint(buf, pos)
        return pos + length
    if wire_type == 5:
        return pos + 4
    raise ValueError(f"Unsupported protobuf wire type: {wire_type}")


def _decode_value(buf: bytes, start: int, end: int) -> Any:
    pos = start
    while pos < end:
        tag, pos = _read_varint(buf, pos)
        field_num = tag >> 3
        wire_type = tag & 0x07
        if field_num == 1 and wire_type == 2:  # string_value
            length, pos = _read_varint(buf, pos)
            return buf[pos : pos + length].decode("utf-8", errors="replace")
        if field_num == 2 and wire_type == 5:  # float_value
            import struct

            return round(struct.unpack_from("<f", buf, pos)[0], 4)
        if field_num == 3 and wire_type == 1:  # double_value
            import struct

            return round(struct.unpack_from("<d", buf, pos)[0], 6)
        if field_num == 4 and wire_type == 0:  # int_value
            val, pos = _read_varint(buf, pos)
            return val
        if field_num == 5 and wire_type == 0:  # uint_value
            val, pos = _read_varint(buf, pos)
            return val
        if field_num == 6 and wire_type == 0:  # sint_value
            val, pos = _read_varint(buf, pos)
            return _zigzag(val)
        if field_num == 7 and wire_type == 0:  # bool_value
            val, pos = _read_varint(buf, pos)
            return bool(val)
        pos = _skip_field(buf, pos, wire_type)
    return None


def _tile_xy_to_lonlat(
    px: float, py: float, extent: int, z: int, x: int, y: int
) -> tuple[float, float]:
    n = 1 << z
    lon = (x + px / extent) / n * 360.0 - 180.0
    merc_y = math.pi * (1.0 - 2.0 * (y + py / extent) / n)
    lat = math.degrees(math.atan(math.sinh(merc_y)))
    return (round(lon, 6), round(lat, 6))


def _decode_geometry(
    geom_ints: list[int], geom_type_num: int, extent: int, z: int, x: int, y: int
) -> list[list[tuple[float, float]]]:
    paths: list[list[tuple[float, float]]] = []
    current: list[tuple[float, float]] = []
    cx = 0
    cy = 0
    i = 0
    n = len(geom_ints)
    while i < n:
        cmd_int = geom_ints[i]
        i += 1
        cmd = cmd_int & 0x07
        count = cmd_int >> 3
        if cmd == 1:  # MoveTo
            for _ in range(count):
                if i + 1 >= n:
                    break
                if current:
                    paths.append(current)
                    current = []
                cx += _zigzag(geom_ints[i])
                cy += _zigzag(geom_ints[i + 1])
                i += 2
                current.append(_tile_xy_to_lonlat(cx, cy, extent, z, x, y))
        elif cmd == 2:  # LineTo
            for _ in range(count):
                if i + 1 >= n:
                    break
                cx += _zigzag(geom_ints[i])
                cy += _zigzag(geom_ints[i + 1])
                i += 2
                current.append(_tile_xy_to_lonlat(cx, cy, extent, z, x, y))
        elif cmd == 7:  # ClosePath
            if current and geom_type_num == 3 and current[0] != current[-1]:
                current.append(current[0])
            if current:
                paths.append(current)
                current = []
        else:
            break
    if current:
        paths.append(current)
    return paths


def _signed_area(ring: list[tuple[float, float]]) -> float:
    area = 0.0
    for idx in range(len(ring) - 1):
        x1, y1 = ring[idx]
        x2, y2 = ring[idx + 1]
        area += x1 * y2 - x2 * y1
    return area * 0.5


def _decode_layer(
    buf: bytes,
    start: int,
    end: int,
    z: int,
    x: int,
    y: int,
    target_layers: set[str] | None,
) -> list[MVTFeature]:
    name = ""
    extent = 4096
    keys: list[str] = []
    values: list[Any] = []
    raw_features: list[tuple[int, int]] = []

    pos = start
    while pos < end:
        tag, pos = _read_varint(buf, pos)
        field_num = tag >> 3
        wire_type = tag & 0x07
        if field_num == 1 and wire_type == 2:  # name
            length, pos = _read_varint(buf, pos)
            name = buf[pos : pos + length].decode("utf-8", errors="replace")
            pos += length
        elif field_num == 2 and wire_type == 2:  # features
            length, pos = _read_varint(buf, pos)
            raw_features.append((pos, pos + length))
            pos += length
        elif field_num == 3 and wire_type == 2:  # keys
            length, pos = _read_varint(buf, pos)
            keys.append(buf[pos : pos + length].decode("utf-8", errors="replace"))
            pos += length
        elif field_num == 4 and wire_type == 2:  # values
            length, pos = _read_varint(buf, pos)
            values.append(_decode_value(buf, pos, pos + length))
            pos += length
        elif field_num == 5 and wire_type == 0:  # extent
            extent, pos = _read_varint(buf, pos)
        else:
            pos = _skip_field(buf, pos, wire_type)

    if target_layers is not None and name not in target_layers:
        return []

    out: list[MVTFeature] = []
    type_names = {1: "Point", 2: "LineString", 3: "Polygon"}

    for f_idx, (f_start, f_end) in enumerate(raw_features):
        fid = f_idx + 1
        tag_ints: list[int] = []
        geom_type_num = 0
        geom_ints: list[int] = []
        fp = f_start
        while fp < f_end:
            ftag, fp = _read_varint(buf, fp)
            ff = ftag >> 3
            fw = ftag & 0x07
            if ff == 1 and fw == 0:  # id
                fid, fp = _read_varint(buf, fp)
            elif ff == 2 and fw == 2:  # tags (packed)
                length, fp = _read_varint(buf, fp)
                t_end = fp + length
                while fp < t_end:
                    v, fp = _read_varint(buf, fp)
                    tag_ints.append(v)
            elif ff == 3 and fw == 0:  # type
                geom_type_num, fp = _read_varint(buf, fp)
            elif ff == 4 and fw == 2:  # geometry (packed)
                length, fp = _read_varint(buf, fp)
                g_end = fp + length
                while fp < g_end:
                    v, fp = _read_varint(buf, fp)
                    geom_ints.append(v)
            else:
                fp = _skip_field(buf, fp, fw)

        geom_name = type_names.get(geom_type_num)
        if not geom_name or not geom_ints:
            continue

        props: dict[str, Any] = {}
        for ti in range(0, len(tag_ints) - 1, 2):
            ki, vi = tag_ints[ti], tag_ints[ti + 1]
            if ki < len(keys) and vi < len(values):
                props[keys[ki]] = values[vi]

        paths = _decode_geometry(geom_ints, geom_type_num, extent, z, x, y)
        if not paths:
            continue

        # For MVT polygons, keep outer rings (filter inner holes for crisp extrusion caps).
        if geom_name == "Polygon":
            # MVT uses CW outer rings in tile Y-down coordinates; after flipping Y to
            # WGS84 Y-up (lat), outer rings have NEGATIVE signed area and holes are POSITIVE.
            outers = [
                r
                for i_r, r in enumerate(paths)
                if len(r) >= 4 and (i_r == 0 or _signed_area(r) < 0)
            ]
            if not outers:
                continue
            paths = outers

        out.append(
            MVTFeature(
                layer=name,
                feature_id=fid,
                geom_type=geom_name,
                properties=props,
                rings=paths,
            )
        )
    return out


def decode_mvt(
    raw_bytes: bytes,
    z: int,
    x: int,
    y: int,
    *,
    target_layers: set[str] | None = None,
) -> list[MVTFeature]:
    """Decode raw (optionally gzip-compressed) MVT PBF bytes into WGS84 features."""
    if raw_bytes[:2] == b"\x1f\x8b":
        data = gzip.decompress(raw_bytes)
    else:
        data = raw_bytes

    features: list[MVTFeature] = []
    pos = 0
    end = len(data)
    while pos < end:
        tag, pos = _read_varint(data, pos)
        field_num = tag >> 3
        wire_type = tag & 0x07
        if field_num == 3 and wire_type == 2:  # layer
            length, pos = _read_varint(data, pos)
            features.extend(
                _decode_layer(data, pos, pos + length, z, x, y, target_layers)
            )
            pos += length
        else:
            pos = _skip_field(data, pos, wire_type)
    return features
