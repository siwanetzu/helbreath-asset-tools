"""AMD maps. The byte layout is documented in docs/amd-format.md."""

from __future__ import annotations

import re
import struct
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator, Union

HEADER_SIZE = 256
TILE_SIZE = 10
BLOCKED, TELEPORT, FARM = 0x80, 0x40, 0x20
_TILE = struct.Struct("<4h2B")


class AmdError(ValueError):
    """The file is not a readable AMD map."""


@dataclass(frozen=True)
class Tile:
    terrain_sprite: int = 0
    terrain_frame: int = 0
    object_sprite: int = 0
    object_frame: int = 0
    flags: int = 0
    reserved: int = 0

    @property
    def blocked(self) -> bool:
        return bool(self.flags & BLOCKED)

    @property
    def teleport(self) -> bool:
        return bool(self.flags & TELEPORT)

    @property
    def farm(self) -> bool:
        return bool(self.flags & FARM)


class AmdMap:
    """A map addressed as ``amap[x, y]``. Unedited maps save byte for byte."""

    def __init__(self, width: int, height: int, fill: Tile = Tile()) -> None:
        if not 0 < width <= 32767 or not 0 < height <= 32767:
            raise AmdError(f"invalid map size {width}x{height}")
        header = f"MAPSIZEX = {width} MAPSIZEY = {height} TILESIZE = {TILE_SIZE}"
        self.width, self.height = width, height
        self._header = header.encode("ascii").ljust(HEADER_SIZE, b"\0")
        self._tiles = bytearray(self._pack(fill) * (width * height))
        self._trailer = b""

    @classmethod
    def from_bytes(cls, data: bytes, name: str = "map") -> "AmdMap":
        if len(data) < HEADER_SIZE:
            raise AmdError(f"{name}: too small to be an AMD map")
        fields = {
            key.decode(): int(value)
            for key, value in re.findall(rb"(MAPSIZEX|MAPSIZEY|TILESIZE)\s*=\s*(\d+)", data[:HEADER_SIZE])
        }
        if "MAPSIZEX" not in fields or "MAPSIZEY" not in fields:
            raise AmdError(f"{name}: the header has no map dimensions")
        if fields.get("TILESIZE", TILE_SIZE) != TILE_SIZE:
            raise AmdError(f"{name}: unsupported tile size {fields['TILESIZE']}")
        width, height = fields["MAPSIZEX"], fields["MAPSIZEY"]
        if not width or not height:
            raise AmdError(f"{name}: invalid map size {width}x{height}")
        end = HEADER_SIZE + width * height * TILE_SIZE
        if len(data) < end:
            raise AmdError(f"{name}: truncated, expected {end} bytes but found {len(data)}")
        result = cls.__new__(cls)
        result.width, result.height = width, height
        result._header = data[:HEADER_SIZE]
        result._tiles = bytearray(data[HEADER_SIZE:end])
        result._trailer = data[end:]
        return result

    @classmethod
    def open(cls, path: Union[str, Path]) -> "AmdMap":
        path = Path(path)
        return cls.from_bytes(path.read_bytes(), path.name)

    def to_bytes(self) -> bytes:
        return self._header + bytes(self._tiles) + self._trailer

    def save(self, path: Union[str, Path]) -> None:
        Path(path).write_bytes(self.to_bytes())

    def __getitem__(self, position: tuple[int, int]) -> Tile:
        return Tile(*_TILE.unpack_from(self._tiles, self._offset(position)))

    def __setitem__(self, position: tuple[int, int], tile: Tile) -> None:
        offset = self._offset(position)
        self._tiles[offset:offset + TILE_SIZE] = self._pack(tile)

    def tiles(self) -> Iterator[tuple[int, int, Tile]]:
        """Every tile as ``(x, y, tile)``, row by row."""
        for index, values in enumerate(_TILE.iter_unpack(self._tiles)):
            yield index % self.width, index // self.width, Tile(*values)

    def _offset(self, position: tuple[int, int]) -> int:
        x, y = position
        if not (0 <= x < self.width and 0 <= y < self.height):
            raise IndexError(f"tile {x},{y} is outside the {self.width}x{self.height} map")
        return (y * self.width + x) * TILE_SIZE

    @staticmethod
    def _pack(tile: Tile) -> bytes:
        try:
            return _TILE.pack(tile.terrain_sprite, tile.terrain_frame, tile.object_sprite,
                              tile.object_frame, tile.flags, tile.reserved)
        except struct.error as error:
            raise AmdError(f"{tile} does not fit the AMD tile format: {error}") from error
