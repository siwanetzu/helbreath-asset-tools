# PAK sprite archives

A PAK holds numbered sprites. Each sprite is one bitmap (a sheet) and a list of
frames cut from it. All numbers are little-endian.

## File

| Offset | Size | Content |
|---|---|---|
| 0 | 20 | `<Pak file header>`, padded with zeros |
| 20 | 4 | Number of sprites, `n` |
| 24 | 8 × n | Sprite table |
| 24 + 8n | | Sprites |

Each table entry is two 32-bit numbers: the sprite's offset from the start of the
file, then its size in bytes. The client uses only the offset.

## Sprite

Offsets here are relative to the start of the sprite.

| Offset | Size | Content |
|---|---|---|
| 0 | 20 | `<Sprite File Header>` |
| 20 | 80 | Unused by the client; normally zero |
| 100 | 4 | Number of frames, `f` |
| 104 | 12 × f | Frames |
| 104 + 12f | 4 | Unused by the client |
| 108 + 12f | | A complete Windows BMP file, including its `BM` header |

## Frame

Six signed 16-bit numbers:

| Offset | Name in client source | Meaning |
|---|---|---|
| 0 | `sx` | Left edge on the sheet |
| 2 | `sy` | Top edge on the sheet |
| 4 | `szx` | Width |
| 6 | `szy` | Height |
| 8 | `pvx` | Horizontal drawing offset (pivot) |
| 10 | `pvy` | Vertical drawing offset (pivot) |

To draw a frame at `(X, Y)`, put its top-left corner at `(X + pvx, Y + pvy)`.
Pivots are often negative, so that a character's anchor sits near its feet.

### A common mistake

Some tools start the frame list at 108 instead of 104. The fields then look like
width, height, pivot and *the next frame's position*, with the first position
stored separately at 104. That reading gives the same pictures if you carry the
position from one record to the next, and scrambled frames if you don't.
Starting at 104 needs no special case, and it is what the client does.

## Transparency

There is no alpha channel. The colour of the sheet's **top-left pixel** is the
transparent colour for the whole sheet.

The client compares colours after reducing them to 16-bit RGB565: 5 bits of red,
6 of green and 5 of blue. Colours that differ only in the dropped low bits count
as the same, so artwork very close to the transparent colour disappears too.

Terrain is drawn without this rule, so every pixel of a ground tile is visible.

## Oddities in shipped files

Found across 1,116 files from one v3.82-derived client:

- Bitmaps are 8-bit or 24-bit, with a few 1-bit ones. None are 16-bit.
- Frames can have zero or negative width or height. They draw nothing.
- Frames can extend past their sheet.
- A 0×0 bitmap can stand in for an unused sprite number.
- The last bitmap can be cut a few bytes short.
- `.apk` files start with the same 17 characters but use another layout, not
  described here.

## File names

The original client builds `sprites\NAME.pak` in a 28-byte buffer. That leaves 15
characters for `NAME`.
