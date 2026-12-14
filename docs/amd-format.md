# AMD maps

A 256-byte text header followed by 10 bytes per tile. Numbers are little-endian.

## Header

ASCII text such as:

```
MAPSIZEX = 300 MAPSIZEY = 300 TILESIZE = 10
```

`TILESIZE` is the size of a tile record in bytes, not pixels. Spacing varies, and
the bytes after the text are not always zero.

## Tiles

Records run left to right, then top to bottom. Tile `(x, y)` starts at
`256 + (y × width + x) × 10`.

| Offset | Size | Meaning |
|---|---|---|
| 0 | 2 | Terrain sprite number, signed |
| 2 | 2 | Terrain frame |
| 4 | 2 | Object sprite number, signed; 0 for none |
| 6 | 2 | Object frame |
| 8 | 1 | Flags |
| 9 | 1 | Unused |

| Flag | Meaning | Read by |
|---|---|---|
| `0x80` | Blocked | Client and server |
| `0x40` | Teleport | Client and server |
| `0x20` | Farmland | Server |

The lower bits are not read by the v3.82 code. These tools keep them unchanged.

The server also treats terrain sprite 19 as water, whatever the flags say.

A teleport flag only marks the tile. Where it leads is set in the server's map
configuration.

## Drawing

Each tile is 32 × 32 pixels. Terrain goes down first, without transparency. Then
objects are drawn row by row, each offset by its frame's
[pivot](pak-format.md#frame). Large objects reach far outside their own tile, so
when you draw part of a map, include objects standing around it.

Sprite numbers are global. The [tile registry](tile-registry.md) turns them into a
PAK file and a sprite inside it.
