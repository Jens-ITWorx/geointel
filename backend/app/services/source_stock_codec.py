"""Compact, lossless storage of the objects of one source stock tile.

A tile used to be one table row per object: about 0.7 kB each, most of it
repeated property names and row overhead. Here the objects of a tile become
one payload: properties per column, identities as one list and coordinates as
one array, each section compressed. The result is several times smaller and
is read in one go.

The encoding is lossless. ``encode`` decodes its own result and compares
every identity, property and geometry (as WKB) before it returns, so a tile
is never stored in a form that reads back differently.

A payload can also keep what a check of each geometry found, so a selection
does not repeat it: on a flood-hazard polygon with thousands of holes that
check takes seconds.

Layout: ``MAGIC``, a little-endian uint32 with the length of the JSON header,
the header, then the compressed sections in the order the header lists them.
"""

from __future__ import annotations

import json
import struct
import zlib
from collections.abc import Sequence
from typing import Any, NamedTuple

import numpy as np
import shapely

MAGIC = b"GST1"


class StockObject(NamedTuple):
    collection: str
    feature_id: str
    properties: dict[str, Any]
    geometry: Any
    # True: valid, also in Lambert 72. A geometry: the repaired Lambert 72
    # form of one that is not. None: not checked, or neither applies.
    checked: Any = None


_UNCHECKED, _VALID, _REPAIRED = 0, 1, 2

_COMPRESSION_LEVEL = 6
# Shapely type ids stored as coordinate arrays: point, line, polygon and
# their multi forms. Anything else (empty, with Z, collections) is kept as WKB.
_ARRAY_TYPES = (0, 1, 3, 4, 5, 6)
_AS_WKB = 255
# Several services round WGS84 coordinates to 8 decimals. Those are stored
# as whole numbers of 1e-8 degree, which compress far better than floats.
_COORDINATE_SCALE = 100_000_000.0


class StockPayloadError(ValueError):
    """A tile payload that cannot be read back or does not match its source."""


def _dumps(value: Any) -> bytes:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def _shuffled(array: np.ndarray) -> bytes:
    """Bytes grouped by significance, which compresses numeric arrays well."""

    flat = np.ascontiguousarray(array).reshape(-1)
    return flat.view(np.uint8).reshape(-1, flat.itemsize).T.tobytes()


def _unshuffled(content: bytes, dtype: str, count: int) -> np.ndarray:
    kind = np.dtype(dtype)
    grouped = np.frombuffer(content, dtype=np.uint8)
    if grouped.size != count * kind.itemsize:
        raise StockPayloadError("A stock tile section has an unexpected size")
    return np.ascontiguousarray(grouped.reshape(kind.itemsize, count).T).reshape(-1).view(kind)


class _Writer:
    def __init__(self) -> None:
        self.sections: list[dict[str, Any]] = []
        self.content: list[bytes] = []

    def add(self, name: str, content: bytes, **details: Any) -> None:
        packed = zlib.compress(content, _COMPRESSION_LEVEL)
        self.sections.append({"name": name, "size": len(packed), **details})
        self.content.append(packed)

    def add_array(self, name: str, array: np.ndarray, **details: Any) -> None:
        self.add(name, _shuffled(array), dtype=array.dtype.str, count=int(array.size), **details)


def _add_coordinates(writer: _Writer, name: str, coordinates: np.ndarray) -> None:
    scaled = np.rint(coordinates * _COORDINATE_SCALE)
    if np.all(np.abs(scaled) < 2**53) and np.array_equal(scaled / _COORDINATE_SCALE, coordinates):
        steps = np.diff(scaled.astype("<i8"), axis=0, prepend=np.zeros((1, 2), dtype="<i8"))
        if np.all(np.abs(steps) < 2**31):
            steps = steps.astype("<i4")
        # x and y apart: neighbouring steps of one axis resemble each other.
        writer.add_array(name, steps.T, encoding="steps")
    else:
        writer.add_array(name, coordinates.astype("<f8").T, encoding="plain")


def _read_coordinates(section: dict[str, Any], content: bytes) -> np.ndarray:
    values = _unshuffled(content, section["dtype"], section["count"]).reshape(2, -1).T
    if section["encoding"] == "steps":
        values = np.cumsum(values.astype("<i8"), axis=0) / _COORDINATE_SCALE
    # Shapely only reads C-ordered coordinate arrays.
    return np.ascontiguousarray(values, dtype=np.float64)


def _encode_unchecked(objects: Sequence[StockObject]) -> bytes:
    writer = _Writer()
    count = len(objects)
    collections = sorted({item[0] for item in objects})
    collection_index = {name: index for index, name in enumerate(collections)}
    writer.add_array("collection", np.array([collection_index[item[0]] for item in objects], dtype="<u2"))
    writer.add("ids", _dumps([item[1] for item in objects]))

    # Properties as columns, one set of columns per distinct list of names, so
    # a missing property and an empty one stay different.
    layouts: dict[tuple[str, ...], int] = {}
    layout_of = np.empty(count, dtype="<u2")
    columns: list[list[list[Any]]] = []
    for position, item in enumerate(objects):
        properties = item[2]
        names = tuple(properties)
        index = layouts.get(names)
        if index is None:
            index = layouts[names] = len(layouts)
            if index >= 2**16:
                raise StockPayloadError("A stock tile has too many different property lists")
            columns.append([[] for _ in names])
        layout_of[position] = index
        for column, value in zip(columns[index], properties.values(), strict=True):
            column.append(value)
    writer.add_array("layout", layout_of)
    writer.add("properties", _dumps([{"names": list(names), "columns": columns[i]} for names, i in layouts.items()]))

    geometries = np.empty(count, dtype=object)
    geometries[:] = [item[3] for item in objects]
    codes = shapely.get_type_id(geometries)
    regular = np.isin(codes, _ARRAY_TYPES) & ~shapely.is_empty(geometries) & ~shapely.has_z(geometries)
    codes = np.where(regular, codes, _AS_WKB).astype("<u1")
    writer.add_array("geometry_type", codes)
    for code in _ARRAY_TYPES:
        chosen = geometries[codes == code]
        if not len(chosen):
            continue
        _, coordinates, offsets = shapely.to_ragged_array(chosen, include_z=False)
        _add_coordinates(writer, f"coordinates{code}", coordinates)
        for level, offset in enumerate(offsets):
            writer.add_array(f"offsets{code}.{level}", np.diff(offset).astype("<u4"))
    others = [bytes(value) for value in shapely.to_wkb(geometries[codes == _AS_WKB])]
    if others:
        writer.add_array("wkb_size", np.array([len(value) for value in others], dtype="<u4"))
        writer.add("wkb", b"".join(others))

    checks = [StockObject(*item).checked for item in objects]
    if any(check is not None for check in checks):
        states = [_UNCHECKED if check is None else _VALID if check is True else _REPAIRED for check in checks]
        writer.add_array("checked", np.array(states, dtype="<u1"))
        repaired = [bytes(shapely.to_wkb(check)) for check, state in zip(checks, states, strict=True) if state == _REPAIRED]
        if repaired:
            writer.add_array("repaired_size", np.array([len(value) for value in repaired], dtype="<u4"))
            writer.add("repaired", b"".join(repaired))

    header = _dumps({"count": count, "collections": collections, "sections": writer.sections})
    return b"".join([MAGIC, struct.pack("<I", len(header)), header, *writer.content])


def _outside(geometries: np.ndarray, bounds: tuple[float, float, float, float]) -> np.ndarray:
    boxes = shapely.bounds(geometries)
    min_x, min_y, max_x, max_y = bounds
    # An empty geometry has NaN bounds and is kept: the caller decides.
    return (boxes[:, 0] > max_x) | (boxes[:, 2] < min_x) | (boxes[:, 1] > max_y) | (boxes[:, 3] < min_y)


def decode(payload: bytes, bounds: tuple[float, float, float, float] | None = None) -> list[StockObject]:
    """The objects of a tile, in stored order.

    With ``bounds``, only objects whose bounding box meets them.
    """

    payload = bytes(payload)
    if payload[:4] != MAGIC or len(payload) < 8:
        raise StockPayloadError("Not a stock tile payload")
    (header_size,) = struct.unpack("<I", payload[4:8])
    try:
        header = json.loads(payload[8 : 8 + header_size])
        position = 8 + header_size
        sections: dict[str, tuple[dict[str, Any], bytes]] = {}
        for section in header["sections"]:
            packed = payload[position : position + section["size"]]
            sections[section["name"]] = (section, zlib.decompress(packed))
            position += section["size"]
    except (KeyError, TypeError, ValueError, zlib.error) as exc:
        raise StockPayloadError("A stock tile payload is damaged") from exc
    if position != len(payload):
        raise StockPayloadError("A stock tile payload has an unexpected size")

    def array(name: str) -> np.ndarray:
        section, content = sections[name]
        return _unshuffled(content, section["dtype"], section["count"])

    count = int(header["count"])
    codes = array("geometry_type")
    geometries = np.empty(count, dtype=object)
    for code in _ARRAY_TYPES:
        name = f"coordinates{code}"
        if name not in sections:
            continue
        coordinates = _read_coordinates(*sections[name])
        offsets = []
        while f"offsets{code}.{len(offsets)}" in sections:
            sizes = array(f"offsets{code}.{len(offsets)}")
            offsets.append(np.concatenate([[0], np.cumsum(sizes, dtype=np.int64)]))
        geometries[codes == code] = shapely.from_ragged_array(
            shapely.GeometryType(code), coordinates, tuple(offsets) if offsets else None
        )

    def wkb_items(name: str) -> list[bytes]:
        content = sections[name][1]
        ends = np.cumsum(array(f"{name}_size"), dtype=np.int64)
        starts = np.concatenate([[0], ends[:-1]])
        return [content[start:end] for start, end in zip(starts.tolist(), ends.tolist(), strict=True)]

    if "wkb" in sections:
        geometries[codes == _AS_WKB] = shapely.from_wkb(wkb_items("wkb"))

    keep = np.ones(count, dtype=bool) if bounds is None else ~_outside(geometries, bounds)
    collections = header["collections"]
    collection_of = array("collection")
    ids = json.loads(sections["ids"][1])
    layout_of = array("layout")
    layouts = json.loads(sections["properties"][1])
    row_of = np.empty(count, dtype=np.int64)
    for index in range(len(layouts)):
        members = layout_of == index
        row_of[members] = np.arange(int(members.sum()))
    checks: list[Any] = [None] * count
    if "checked" in sections:
        states = array("checked")
        for item in np.flatnonzero(states == _VALID).tolist():
            checks[item] = True
        if "repaired" in sections:
            for item, content in zip(np.flatnonzero(states == _REPAIRED).tolist(), wkb_items("repaired"), strict=True):
                if keep[item]:
                    checks[item] = shapely.from_wkb(content)
    objects: list[StockObject] = []
    for item in np.flatnonzero(keep).tolist():
        layout = layouts[layout_of[item]]
        row = row_of[item]
        properties = {
            name: column[row] for name, column in zip(layout["names"], layout["columns"], strict=True)
        }
        objects.append(
            StockObject(collections[collection_of[item]], ids[item], properties, geometries[item], checks[item])
        )
    return objects


def encode(objects: Sequence[StockObject]) -> bytes:
    """One checked payload for the objects of a tile."""

    payload = _encode_unchecked(objects)
    restored = decode(payload)
    if len(restored) != len(objects):
        raise StockPayloadError("A stock tile payload lost objects")
    for before, after in zip(objects, restored, strict=True):
        if before[:2] != after[:2] or _dumps(before[2]) != _dumps(after[2]):
            raise StockPayloadError(f"A stock tile payload changed object {before[1]}")
        found, kept = StockObject(*before).checked, after.checked
        if (found is None or found is True) != (kept is None or kept is True) or (
            shapely.to_wkb(found) != shapely.to_wkb(kept) if isinstance(found, shapely.Geometry) else found is not kept
        ):
            raise StockPayloadError(f"A stock tile payload changed the check of object {before[1]}")
    if objects and not np.array_equal(
        shapely.to_wkb([item[3] for item in objects]), shapely.to_wkb([item[3] for item in restored])
    ):
        raise StockPayloadError("A stock tile payload changed a geometry")
    return payload
