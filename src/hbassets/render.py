"""Draw AMD maps with the PAK tiles they refer to."""

from __future__ import annotations

import json
from collections import Counter
from functools import lru_cache
from pathlib import Path
from typing import Optional, Union

from PIL import Image, ImageDraw

from .amd import AmdMap
from .pak import PakError, PakFile, Sprite

TILE_PIXELS = 32
_CHUNK = 32     # tiles drawn at once
_OVERHANG = 24  # tiles searched around a chunk for objects reaching into it
_MAX_SIDE = 16384


class TileRegistry:
    """Which PAK supplies each tile sprite ID, as the client registers them."""

    def __init__(self, entries: list[dict]) -> None:
        self._owners: dict[int, tuple[str, int]] = {}
        # Later registrations replace earlier ones, as in the client. In v3.82
        # that decides sprite 238, claimed by both objects5 and objects6.
        for entry in entries:
            for local in range(entry["count"]):
                self._owners[entry["start"] + local] = (entry["pak"], local)

    @classmethod
    def load(cls, path: Optional[Union[str, Path]] = None) -> "TileRegistry":
        """Read a registry file, or the bundled v3.82 one."""
        path = Path(path) if path else Path(__file__).with_name("tiles-v382.json")
        try:
            return cls(json.loads(path.read_text(encoding="utf-8"))["entries"])
        except (KeyError, TypeError, ValueError) as error:
            raise ValueError(f"{path.name}: not a valid tile registry ({error!r})") from error

    def locate(self, sprite_id: int) -> tuple[str, int]:
        try:
            return self._owners[sprite_id]
        except KeyError:
            raise LookupError(f"tile sprite {sprite_id} is not in the registry") from None


class TileSet:
    """Loads tile frames from a directory of PAK files, ignoring name case."""

    def __init__(self, directory: Union[str, Path], registry: Optional[TileRegistry] = None) -> None:
        self.registry = registry or TileRegistry.load()
        self._paths = {path.name.lower(): path for path in Path(directory).iterdir() if path.is_file()}
        self.problems: Counter = Counter()
        self._pak = lru_cache(maxsize=8)(self._load_pak)
        self._sprite = lru_cache(maxsize=64)(self._load_sprite)
        self.frame = lru_cache(maxsize=4096)(self._load_frame)

    def _load_pak(self, name: str) -> PakFile:
        path = self._paths.get(name.lower())
        if path is None:
            raise LookupError(f"{name} is missing")
        return PakFile.open(path)

    def _load_sprite(self, sprite_id: int) -> Union[Sprite, str]:
        try:
            name, local = self.registry.locate(sprite_id)
            return self._pak(name)[local]
        except (LookupError, PakError) as error:
            return str(error.args[0])

    def _load_frame(self, sprite_id: int, frame: int, opaque: bool):
        """``(image, pivot_x, pivot_y)``, or None after recording the problem."""
        sprite = self._sprite(sprite_id)
        if isinstance(sprite, str):
            self.problems[sprite] += 1
            return None
        if not 0 <= frame < len(sprite.frames):
            self.problems[f"tile sprite {sprite_id} has no frame {frame}"] += 1
            return None
        record = sprite.frames[frame]
        return sprite.frame_image(frame, opaque), record.pivot_x, record.pivot_y


def _draw(amap: AmdMap, tiles: TileSet, left: int, top: int, width: int, height: int,
          objects: bool) -> Image.Image:
    canvas = Image.new("RGB", (width * TILE_PIXELS, height * TILE_PIXELS))
    for y in range(top, top + height):
        for x in range(left, left + width):
            tile = amap[x, y]
            found = tiles.frame(tile.terrain_sprite, tile.terrain_frame, True)
            if found:
                canvas.paste(found[0].convert("RGB"), ((x - left) * TILE_PIXELS, (y - top) * TILE_PIXELS))
    if not objects:
        return canvas
    for y in range(max(0, top - _OVERHANG), min(amap.height, top + height + _OVERHANG)):
        for x in range(max(0, left - _OVERHANG), min(amap.width, left + width + _OVERHANG)):
            tile = amap[x, y]
            if tile.object_sprite <= 0:
                continue
            found = tiles.frame(tile.object_sprite, tile.object_frame, False)
            if found:
                image, pivot_x, pivot_y = found
                canvas.paste(image, ((x - left) * TILE_PIXELS + pivot_x,
                                     (y - top) * TILE_PIXELS + pivot_y), image)
    return canvas


def render_map(amap: AmdMap, tiles: TileSet, bounds: Optional[tuple[int, int, int, int]] = None,
               shrink: int = 1, objects: bool = True, show_flags: bool = False) -> Image.Image:
    """Render ``bounds`` (x, y, width, height in tiles), or the whole map.

    ``shrink`` divides the output size: 1 is 32 pixels per tile, 8 is 4.
    Missing tiles stay black and are counted in ``tiles.problems``.
    """
    left, top, width, height = bounds or (0, 0, amap.width, amap.height)
    if left < 0 or top < 0 or width <= 0 or height <= 0 or \
            left + width > amap.width or top + height > amap.height:
        raise ValueError(f"bounds are outside the {amap.width}x{amap.height} map")
    if shrink not in (1, 2, 4, 8, 16, 32):
        raise ValueError("shrink must be 1, 2, 4, 8, 16 or 32")
    cell = TILE_PIXELS // shrink
    if max(width, height) * cell > _MAX_SIDE:
        raise ValueError(
            f"the image would be {width * cell}x{height * cell} pixels; use smaller bounds or a larger shrink")
    result = Image.new("RGB", (width * cell, height * cell))
    for y in range(0, height, _CHUNK):
        for x in range(0, width, _CHUNK):
            columns, rows = min(_CHUNK, width - x), min(_CHUNK, height - y)
            chunk = _draw(amap, tiles, left + x, top + y, columns, rows, objects)
            if shrink > 1:
                chunk = chunk.resize((columns * cell, rows * cell), Image.Resampling.BOX)
            result.paste(chunk, (x * cell, y * cell))
    return _overlay_flags(result, amap, left, top, width, height, cell) if show_flags else result


def _overlay_flags(image: Image.Image, amap: AmdMap, left: int, top: int, width: int, height: int,
                   cell: int) -> Image.Image:
    overlay = Image.new("RGBA", image.size)
    draw = ImageDraw.Draw(overlay)
    for y in range(height):
        for x in range(width):
            tile = amap[left + x, top + y]
            color = ((60, 120, 255, 150) if tile.teleport else (255, 40, 40, 90) if tile.blocked
                     else (60, 220, 60, 90) if tile.farm else None)
            if color:
                draw.rectangle((x * cell, y * cell, (x + 1) * cell - 1, (y + 1) * cell - 1), fill=color)
    return Image.alpha_composite(image.convert("RGBA"), overlay).convert("RGB")
