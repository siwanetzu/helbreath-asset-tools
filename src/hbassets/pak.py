"""PAK sprite archives. The byte layout is documented in docs/pak-format.md."""

from __future__ import annotations

import io
import struct
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Optional, Sequence, Union

from PIL import Image, ImageChops

FILE_MAGIC = b"<Pak file header>"
SPRITE_MAGIC = b"<Sprite File Header>"
DEFAULT_KEY = (255, 0, 255)

_TABLE = 24          # first entry of the sprite table
_FRAME_COUNT = 100   # relative to the start of a sprite
_FRAMES = 104
_MAX_FRAMES = 10000


class PakError(ValueError):
    """The file is not a PAK this library can read, or cannot be written."""


@dataclass(frozen=True)
class Frame:
    """A rectangle on the sheet, plus where it is drawn relative to its anchor."""

    x: int
    y: int
    width: int
    height: int
    pivot_x: int = 0
    pivot_y: int = 0

    @property
    def drawable(self) -> bool:
        """Some shipped PAKs hold empty or negative placeholder frames."""
        return self.width > 0 and self.height > 0


def _rgb565(color: Sequence[int]) -> int:
    return (color[0] >> 3) << 11 | (color[1] >> 2) << 5 | color[2] >> 3


def _key_mask(rgb: Image.Image, key: Sequence[int]) -> Image.Image:
    """255 where a pixel equals the colour key once reduced to RGB565."""
    mask = Image.new("L", rgb.size, 255)
    for band, value, shift in zip(rgb.split(), key, (3, 2, 3)):
        table = [255 if level >> shift == value >> shift else 0 for level in range(256)]
        mask = ImageChops.darker(mask, band.point(table))
    return mask


@dataclass
class Sprite:
    """One sheet and its frames. ``sheet`` is RGB, exactly as stored."""

    sheet: Image.Image
    frames: list[Frame]

    @property
    def color_key(self) -> tuple[int, int, int]:
        """The game treats the sheet's top-left colour as transparent."""
        return self.sheet.getpixel((0, 0))[:3]

    def rgba(self) -> Image.Image:
        """The sheet with colour-keyed pixels transparent.

        Their RGB values are kept, so terrain, which the game draws without the
        key, is not damaged.
        """
        image = self.sheet.convert("RGBA")
        image.putalpha(ImageChops.invert(_key_mask(self.sheet, self.color_key)))
        return image

    def frame_image(self, index: int, opaque: bool = False) -> Image.Image:
        """Crop one frame. Placeholder frames become a 1x1 transparent image."""
        if not 0 <= index < len(self.frames):
            raise IndexError(f"frame {index} is outside 0..{len(self.frames) - 1}")
        frame = self.frames[index]
        if not frame.drawable:
            return Image.new("RGBA", (1, 1), (0, 0, 0, 0))
        box = (frame.x, frame.y, frame.x + frame.width, frame.y + frame.height)
        crop = self.sheet.crop(box)
        image = crop.convert("RGBA")
        if not opaque:
            visible = ImageChops.invert(_key_mask(crop, self.color_key))
            # Parts of a frame that fall outside the sheet are never drawn.
            inside = Image.new("L", self.sheet.size, 255).crop(box)
            image.putalpha(ImageChops.darker(visible, inside))
        return image


class PakFile:
    """A PAK opened for reading. Sprites are decoded on demand: ``pak[3]``."""

    def __init__(self, data: bytes, name: str = "PAK") -> None:
        self.name = name
        self._data = data
        if data[:len(FILE_MAGIC)] != FILE_MAGIC or len(data) < _TABLE:
            raise PakError(f"{name}: missing PAK header")
        count = struct.unpack_from("<I", data, 20)[0]
        if _TABLE + count * 8 > len(data):
            raise PakError(f"{name}: sprite table is truncated")
        self._offsets = [
            struct.unpack_from("<I", data, _TABLE + index * 8)[0] for index in range(count)
        ]
        if count and self._offsets[0] < _TABLE + count * 8:
            raise PakError(f"{name}: unsupported PAK variant (sprites overlap the table)")

    @classmethod
    def open(cls, path: Union[str, Path]) -> "PakFile":
        path = Path(path)
        return cls(path.read_bytes(), path.name)

    def __len__(self) -> int:
        return len(self._offsets)

    def __iter__(self):
        return (self[index] for index in range(len(self)))

    def __getitem__(self, index: int) -> Sprite:
        frames, bitmap = self._locate(index)
        width, height, bits = self.sheet_info(index)
        if not width or not height:
            # Shipped PAKs use 0x0 bitmaps to keep a sprite number reserved.
            return Sprite(Image.new("RGB", (1, 1)), frames)
        data = self._data[bitmap:]
        stride = (width * bits + 31) // 32 * 4
        missing = struct.unpack_from("<I", data, 10)[0] + stride * height - len(data)
        if 0 < missing <= stride:
            data += bytes(missing)  # some shipped files are cut a few bytes short
        try:
            with Image.open(io.BytesIO(data), formats=["BMP"]) as image:
                sheet = image.convert("RGB")
        except (OSError, SyntaxError, ValueError, struct.error) as error:
            raise PakError(f"{self.name}: sprite {index} has an unreadable bitmap: {error}") from error
        return Sprite(sheet, frames)

    def frames(self, index: int) -> list[Frame]:
        """Frame records only, without decoding the bitmap."""
        return self._locate(index)[0]

    def sheet_info(self, index: int) -> tuple[int, int, int]:
        """(width, height, bits per pixel) without decoding the bitmap."""
        bitmap = self._locate(index)[1]
        try:
            width, height, _, bits = struct.unpack_from("<iiHH", self._data, bitmap + 18)
        except struct.error as error:
            raise PakError(f"{self.name}: sprite {index} has a truncated bitmap") from error
        return width, abs(height), bits

    def _locate(self, index: int) -> tuple[list[Frame], int]:
        if not 0 <= index < len(self._offsets):
            raise IndexError(f"{self.name}: sprite {index} is outside 0..{len(self) - 1}")
        start, data = self._offsets[index], self._data
        if start + _FRAMES > len(data):
            raise PakError(f"{self.name}: sprite {index} starts beyond the end of the file")
        count = struct.unpack_from("<i", data, start + _FRAME_COUNT)[0]
        bitmap = start + _FRAMES + 12 * count + 4
        if not 0 <= count <= _MAX_FRAMES or bitmap > len(data):
            raise PakError(f"{self.name}: sprite {index} has an invalid frame count ({count})")
        if data[bitmap:bitmap + 2] != b"BM":
            raise PakError(f"{self.name}: sprite {index} has no bitmap where one is expected")
        frames = [
            Frame(*struct.unpack_from("<6h", data, start + _FRAMES + 12 * number))
            for number in range(count)
        ]
        return frames, bitmap


def _choose_key(rgb: Image.Image, visible: Image.Image, preferred: Sequence[int]) -> tuple[int, int, int]:
    """Pick a key no visible pixel uses, so artwork never gets holes in it."""
    candidates = [tuple(preferred), DEFAULT_KEY, (0, 255, 0), (0, 255, 255), (255, 255, 0), (0, 0, 255)]
    candidates += [(r, g, b) for r in range(0, 256, 40) for g in range(0, 256, 40) for b in range(0, 256, 40)]
    for key in candidates:
        if ImageChops.darker(_key_mask(rgb, key), visible).getbbox() is None:
            return key
    raise PakError("the sheet uses every candidate colour key; reduce its colours")


def _flatten(image: Image.Image, key: Optional[Sequence[int]]) -> Image.Image:
    """Turn transparency into a colour key. Alpha below 128 is transparent."""
    rgba = image.convert("RGBA")
    rgb = rgba.convert("RGB")
    visible = rgba.getchannel("A").point([0] * 128 + [255] * 128)
    if visible.getextrema() == (255, 255):
        return rgb
    if visible.getpixel((0, 0)):
        raise PakError(
            "the sheet's top-left pixel must be transparent, because the game reads "
            "the colour key from it; leave a one-pixel transparent border"
        )
    chosen = _choose_key(rgb, visible, key or DEFAULT_KEY)
    flat = Image.new("RGB", rgb.size, chosen)
    flat.paste(rgb, mask=visible)
    return flat


def build_sheet(
    frames: Iterable[tuple[Image.Image, int, int]], max_width: int = 512
) -> tuple[Image.Image, list[Frame]]:
    """Lay ``(image, pivot_x, pivot_y)`` frames out on one transparent sheet."""
    source = [(image.convert("RGBA"), px, py) for image, px, py in frames]
    if not source:
        raise PakError("a sprite needs at least one frame")
    max_width = max(max_width, max(image.width for image, _, _ in source) + 2)
    x = y = 1
    row = used = 0
    records = []
    for image, pivot_x, pivot_y in source:
        if x > 1 and x + image.width + 1 > max_width:
            x, y, row = 1, y + row + 1, 0
        records.append(Frame(x, y, image.width, image.height, pivot_x, pivot_y))
        x += image.width + 1
        row, used = max(row, image.height), max(used, x)
    sheet = Image.new("RGBA", (used, y + row + 1), (0, 0, 0, 0))
    for (image, _, _), record in zip(source, records):
        sheet.paste(image, (record.x, record.y))
    return sheet, records


def write_pak(
    path: Union[str, Path],
    sprites: Iterable[tuple[Image.Image, Sequence[Frame], Optional[Sequence[int]]]],
    allow_outside: bool = False,
) -> None:
    """Write ``(sheet, frames, preferred_color_key_or_None)`` sprites as a PAK.

    Sheets are stored as 24-bit bitmaps. A sheet with no transparent pixels is
    written unchanged. Frames must lie on their sheet unless ``allow_outside`` is
    set, which is only useful for repacking shipped files that break that rule.
    """
    blocks = []
    for number, (sheet, frames, key) in enumerate(sprites):
        output = io.BytesIO()
        output.write(SPRITE_MAGIC.ljust(_FRAME_COUNT, b"\0"))
        output.write(struct.pack("<I", len(frames)))
        for frame in frames:
            if frame.drawable and not allow_outside and (
                frame.x < 0 or frame.y < 0
                or frame.x + frame.width > sheet.width or frame.y + frame.height > sheet.height
            ):
                raise PakError(f"sprite {number}: {frame} is outside its {sheet.width}x{sheet.height} sheet")
            try:
                output.write(struct.pack(
                    "<6h", frame.x, frame.y, frame.width, frame.height, frame.pivot_x, frame.pivot_y))
            except struct.error as error:
                raise PakError(f"sprite {number}: {frame} does not fit in 16-bit fields") from error
        output.write(bytes(4))
        try:
            _flatten(sheet, key).save(output, "BMP")
        except PakError as error:
            raise PakError(f"sprite {number}: {error}") from error
        blocks.append(output.getvalue())
    if not blocks:
        raise PakError("a PAK needs at least one sprite")
    offset = _TABLE + 8 * len(blocks)
    table = bytearray()
    for block in blocks:
        table += struct.pack("<II", offset, len(block))
        offset += len(block)
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(
        FILE_MAGIC.ljust(20, b"\0") + struct.pack("<I", len(blocks)) + bytes(table) + b"".join(blocks))
