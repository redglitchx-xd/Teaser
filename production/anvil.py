"""Read-only reader for the supplied Java Anvil world (post-1.13 format).

Only the NBT tags needed by level.dat and region chunk block states are
implemented. No world files are modified.
"""
from __future__ import annotations
import gzip
import os
import re
import struct
import zlib

import numpy as np

END, BYTE, SHORT, INT, LONG, FLOAT, DOUBLE, BYTE_ARRAY, STRING, LIST, COMPOUND, INT_ARRAY, LONG_ARRAY = range(13)
_u8 = struct.Struct(">B").unpack_from
_i8 = struct.Struct(">b").unpack_from
_i16 = struct.Struct(">h").unpack_from
_u16 = struct.Struct(">H").unpack_from
_i32 = struct.Struct(">i").unpack_from
_i64 = struct.Struct(">q").unpack_from
_f32 = struct.Struct(">f").unpack_from
_f64 = struct.Struct(">d").unpack_from


def _read(buf, pos, tag):
    if tag == BYTE:
        return _i8(buf, pos)[0], pos + 1
    if tag == SHORT:
        return _i16(buf, pos)[0], pos + 2
    if tag == INT:
        return _i32(buf, pos)[0], pos + 4
    if tag == LONG:
        return _i64(buf, pos)[0], pos + 8
    if tag == FLOAT:
        return _f32(buf, pos)[0], pos + 4
    if tag == DOUBLE:
        return _f64(buf, pos)[0], pos + 8
    if tag == BYTE_ARRAY:
        n = _i32(buf, pos)[0]
        pos += 4
        return np.frombuffer(buf, dtype=np.uint8, count=n, offset=pos), pos + n
    if tag == STRING:
        n = _u16(buf, pos)[0]
        pos += 2
        return buf[pos:pos + n].decode("utf-8", "replace"), pos + n
    if tag == LIST:
        child, n = buf[pos], _i32(buf, pos + 1)[0]
        pos += 5
        out = []
        for _ in range(n):
            value, pos = _read(buf, pos, child)
            out.append(value)
        return out, pos
    if tag == COMPOUND:
        out = {}
        while True:
            child = buf[pos]
            pos += 1
            if child == END:
                return out, pos
            n = _u16(buf, pos)[0]
            pos += 2
            name = buf[pos:pos + n].decode("utf-8", "replace")
            pos += n
            out[name], pos = _read(buf, pos, child)
    if tag == INT_ARRAY:
        n = _i32(buf, pos)[0]
        pos += 4
        return np.frombuffer(buf, dtype=">i4", count=n, offset=pos), pos + n * 4
    if tag == LONG_ARRAY:
        n = _i32(buf, pos)[0]
        pos += 4
        return np.frombuffer(buf, dtype=">u8", count=n, offset=pos), pos + n * 8
    raise ValueError(f"Unsupported NBT tag {tag} at byte {pos}")


def parse_nbt(buf: bytes):
    if buf[:2] == b"\x1f\x8b":
        buf = gzip.decompress(buf)
    elif buf[:1] == b"\x78":
        buf = zlib.decompress(buf)
    if not buf or buf[0] != COMPOUND:
        raise ValueError("Expected a compound NBT root")
    name_len = _u16(buf, 1)[0]
    result, _ = _read(buf, 3 + name_len, COMPOUND)
    return result


def load_nbt(path):
    with open(path, "rb") as stream:
        return parse_nbt(stream.read())


def unpack_palette(data, bits, count=4096):
    """Decode post-1.16 palette longs; each value stays within its long."""
    per_long = 64 // bits
    words = np.asarray(data, dtype=np.uint64)
    shifts = np.arange(per_long, dtype=np.uint64) * np.uint64(bits)
    mask = np.uint64((1 << bits) - 1)
    values = ((words[:, None] >> shifts[None, :]) & mask).reshape(-1)
    return values[:count].astype(np.uint32)


def list_regions(folder):
    # Deliberately exclude legacy .mcr files when a converted .mca exists.
    return sorted(os.path.join(folder, f) for f in os.listdir(folder) if f.endswith(".mca"))


class Region:
    def __init__(self, path):
        self.path = path
        match = re.search(r"r\.(-?\d+)\.(-?\d+)\.mc[ar]$", path)
        if not match:
            raise ValueError(f"Not a Java Anvil .mca file: {path}")
        self.rx, self.rz = map(int, match.groups())
        with open(path, "rb") as stream:
            self.data = stream.read()

    def chunks(self):
        if len(self.data) < 8192:
            return
        for slot in range(1024):
            sector = int.from_bytes(self.data[slot * 4:slot * 4 + 3], "big")
            if not sector:
                continue
            offset = sector * 4096
            length = _i32(self.data, offset)[0]
            compression = self.data[offset + 4]
            raw = self.data[offset + 5:offset + 4 + length]
            if compression == 1:
                raw = gzip.decompress(raw)
            elif compression == 2:
                raw = zlib.decompress(raw)
            elif compression != 3:
                raise ValueError(f"Unknown Anvil compression type {compression} in {self.path}")
            yield (self.rx * 32 + slot % 32, self.rz * 32 + slot // 32), parse_nbt(raw)
